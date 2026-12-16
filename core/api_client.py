"""Single-model video API adapters. No implicit retries or model failover."""
from contextlib import ExitStack
import mimetypes
import json
from pathlib import Path
from urllib.parse import quote, urlsplit
from .builtin_relay import BUILTIN_RELAY
from .http_client import HttpClient, RequestError, extract, objects
from .model_catalog import DOCS_VIDEO_FAMILY, submission_block_reason, family_for
from .model_parameters import GROK, H3, V3_MODELS, validate_task_parameters, model_prompt
from .log_redaction import redact_text, redact_structure


_MODEL_FIELDS = {
    'id', 'object', 'created', 'owned_by', 'name', 'display_name',
    'description', 'kind', 'type', 'supported_endpoint_types',
    'capabilities', 'aliases', 'pricing_text', 'price', 'pricing', 'cost',
    'resolutions', 'ratios', 'durations', 'audio', 'seed', 'max_images', 'max_videos', 'max_audios',
}


class SubmissionUncertain(RequestError):
    """A creation may have been accepted; repeating POST is unsafe."""
    pass


def _reference_fetch_failure(payload):
    for obj in objects(payload):
        error = obj.get('error')
        details = (error, obj) if isinstance(error, dict) else (obj,)
        for detail in details:
            code = detail.get('code')
            message = detail.get('message')
            if code == 'video_generation_failed' and isinstance(message, str) and '远程图片下载' in message:
                return dict(category='upstream_reference_fetch_failed', code=code, message=message,
                            guidance='上游/中转站参考图拉取或校验失败（服务商侧）。可直接重试；若反复失败，'
                                     '请改用标准 JPEG/PNG，并联系中转站确认其图床对模型侧可达。')
    return None


_PRECREATION_STATUS_CODES = {401, 402, 403}
_QUOTA_MARKERS = (
    'insufficient_user_quota', 'insufficient_quota', 'quota', 'balance', 'arrears',
    '额度', '余额', '欠费', '预扣费',
)
_AUTH_MARKERS = (
    'invalid_api_key', 'unauthorized', 'unauthenticated', 'authentication',
    'permission', 'api key', 'token', '鉴权', '授权', '密钥无效',
)
_FORBIDDEN_CONTEXT_MARKERS = (
    'authentication', 'unauthorized', 'permission', 'api key', 'token', '鉴权', '授权', '密钥',
)


def _error_text_parts(payload):
    """Flatten nested provider errors, including JSON stored in message strings."""
    if isinstance(payload, dict):
        for key, value in payload.items():
            yield str(key)
            yield from _error_text_parts(value)
        return
    if isinstance(payload, (list, tuple)):
        for value in payload:
            yield from _error_text_parts(value)
        return
    if isinstance(payload, str):
        text = payload.strip()
        if text:
            try:
                nested = json.loads(text)
            except (TypeError, ValueError):
                nested = None
            if isinstance(nested, (dict, list)):
                yield from _error_text_parts(nested)
            yield payload
        return
    if payload is not None:
        yield str(payload)


def _has_task_identifier(payload):
    if isinstance(payload, dict):
        for key, value in payload.items():
            if key in {'task_id', 'id'} and value is not None and not isinstance(value, bool) and str(value).strip():
                return True
            if _has_task_identifier(value):
                return True
    elif isinstance(payload, (list, tuple)):
        return any(_has_task_identifier(value) for value in payload)
    elif isinstance(payload, str):
        try:
            nested = json.loads(payload)
        except (TypeError, ValueError):
            return False
        return _has_task_identifier(nested)
    return False


def _precreation_rejection_kind(status_code, payload):
    """Return quota/auth for a certain pre-creation rejection, otherwise ''."""
    if status_code not in _PRECREATION_STATUS_CODES or _has_task_identifier(payload):
        return ''
    text = ' '.join(_error_text_parts(payload)).casefold()
    if any(marker.casefold() in text for marker in _QUOTA_MARKERS):
        return 'quota'
    if any(marker.casefold() in text for marker in _AUTH_MARKERS):
        return 'auth'
    # "forbidden" alone is deliberately insufficient: WAF and routing failures
    # must remain uncertain unless the response also carries auth semantics.
    if 'forbidden' in text and any(marker.casefold() in text for marker in _FORBIDDEN_CONTEXT_MARKERS):
        return 'auth'
    return ''


def _is_definitive_precreation_rejection(status_code, payload):
    """Whether a response proves the provider rejected creation before a task existed."""
    return bool(_precreation_rejection_kind(status_code, payload))


def _precreation_rejection_message(status_code, payload):
    kind = _precreation_rejection_kind(status_code, payload)
    detail = '；'.join(dict.fromkeys(_error_text_parts(payload))) or '上游未提供详细原因'
    if len(detail) > 1600:
        detail = detail[:1597] + '...'
    if kind == 'quota':
        action = '请充值后重新生成'
        label = '服务商返回额度不足'
    else:
        action = '请检查 API Key/权限后重新生成'
        label = '服务商鉴权失败'
    return f'{label}（HTTP {status_code}）：{detail}；本次未创建任务、未扣费；{action}'


def _has_error_object(payload):
    return isinstance(payload, dict) and isinstance(payload.get('error'), (dict, str))


def _detail_object(payload):
    if not isinstance(payload, dict) or _has_error_object(payload):
        return None
    data = payload.get('data')
    return data if isinstance(data, dict) else payload if 'id' in payload else None


def _clean_model_record(row, wire_id=None):
    """Copy only documented model metadata and never provider credentials."""
    result = {key: row[key] for key in _MODEL_FIELDS if key in row}
    result['id'] = wire_id or str(row.get('id', '')).strip()
    if 'capabilities' in result:
        if not isinstance(result['capabilities'], dict):
            result.pop('capabilities', None)
        else:
            # Capabilities are structured provider metadata; preserve only the
            # fields consumed by the catalog and drop arbitrary nested values.
            result['capabilities'] = {
                key: result['capabilities'][key]
                for key in ('resolutions', 'ratios', 'durations', 'audio', 'seed', 'max_images', 'max_videos', 'max_audios')
                if key in result['capabilities']
            }
    return result


class ApiClient(HttpClient):
    def __init__(self, base_url=BUILTIN_RELAY['base_url'], api_key='', debug_mode=False, log_secrets=(), **kwargs):
        self.log_secrets = tuple(log_secrets)
        super().__init__(api_key, **kwargs)
        self.base_url = base_url.strip().rstrip('/')
        self.debug_mode = debug_mode

    def redact(self, text):
        return redact_text(text, (self.api_key, *self.log_secrets))

    def _debug_request(self, endpoint, payload, multipart=False):
        enabled = self.debug_mode() if callable(self.debug_mode) else self.debug_mode
        if enabled:
            kind = 'multipart/form-data（文件清单，不输出二进制）' if multipart else 'application/json'
            self.log(self.redact(f'请求: POST {self.base_url + endpoint}；Content-Type={kind}；Authorization: Bearer [REDACTED]'), 'debug')
            # Redact string values before JSON escaping, including credentials
            # accidentally present in prompt text or reference URLs.
            sanitized = redact_structure(payload, self.redact)
            self.log('请求体: ' + json.dumps(sanitized, ensure_ascii=False), 'debug')

    def create_task(self, model, prompt, image_urls, params, catalog=None, idempotency_key=None):
        family = family_for(model, catalog)
        blocked = submission_block_reason(model, catalog)
        if blocked:
            raise ValueError(blocked)
        endpoint = '/videos' if family in ('MiniMax-H3', GROK, 'happywan', DOCS_VIDEO_FAMILY) else '/video/generations'
        idempotency_key = (idempotency_key or '').strip() or None
        try:
            references = params.get('image_paths', image_urls) if family == GROK else image_urls
            if not isinstance(references, (list, tuple)):
                raise ValueError('参数校验失败：参考图必须是数组')
            fields = validate_task_parameters(model, prompt, params, len(references), catalog)
            if family != GROK:
                for url in references:
                    if not isinstance(url, str) or urlsplit(url).scheme not in ('http', 'https') or not urlsplit(url).hostname:
                        raise ValueError('参数校验失败：参考图必须是有效的 HTTP/HTTPS 图片 URL')
            payload = dict(model=model, prompt=model_prompt(model, prompt, catalog), **fields)
            if family != H3 or image_urls:
                payload['images'] = image_urls
            with ExitStack() as stack:
                if family == GROK:
                    # Grok requires real files: params.image_paths (or the third argument) holds local paths.
                    # Text-only fields use (None, value) to force multipart even with no images.
                    files = [(key, (None, value)) for key, value in dict(model=model, prompt=prompt, **fields).items()]
                    manifest = dict(model=model, prompt=prompt, **fields, input_reference=[])
                    for value in references:
                        if not isinstance(value, (str, Path)) or not Path(value).is_file():
                            raise ValueError('参数校验失败：Grok 参考图必须是存在的本地文件')
                        path = Path(value)
                        stream = stack.enter_context(path.open('rb'))
                        files.append(('input_reference', (path.name, stream, mimetypes.guess_type(path.name)[0] or 'application/octet-stream')))
                        manifest['input_reference'].append(dict(filename=path.name, path=str(path.resolve()), size_bytes=path.stat().st_size,
                                                                content_type=mimetypes.guess_type(path.name)[0] or 'application/octet-stream'))
                    self._debug_request(endpoint, manifest, multipart=True)
                    response = stack.enter_context(self._create_request(endpoint, files=files, idempotency_key=idempotency_key))
                else:
                    self._debug_request(endpoint, payload)
                    response = stack.enter_context(self._create_request(endpoint, json=payload, idempotency_key=idempotency_key))
                self.last_submit_status = response.status_code
                try:
                    raw = self.json(response)
                except RequestError as error:
                    safe_text = self.redact(response.text)
                    if _is_definitive_precreation_rejection(response.status_code, safe_text):
                        raise RequestError(
                            _precreation_rejection_message(response.status_code, safe_text),
                            response.status_code, safe_text) from None
                    raise SubmissionUncertain(str(error), response.status_code) from None
                task_id = extract(raw, ('task_id', 'id'))
                if isinstance(task_id, (str, int)) and not isinstance(task_id, bool) and str(task_id).strip():
                    return str(task_id).strip()
                safe_text = self.redact(response.text)
                message = f'HTTP {response.status_code}: 创建响应缺少 task_id/id：{safe_text}'
                if response.status_code in {400, 422}:
                    raise RequestError(message, response.status_code, safe_text)
                if _is_definitive_precreation_rejection(response.status_code, safe_text):
                    raise RequestError(
                        _precreation_rejection_message(response.status_code, safe_text),
                        response.status_code, safe_text)
                raise SubmissionUncertain(message, response.status_code, safe_text)
        except Exception as error:
            self.log(f'提交失败：{self.redact(error)}', 'error')
            raise

    def _create_request(self, endpoint, idempotency_key=None, **kwargs):
        headers = {'Idempotency-Key': idempotency_key} if idempotency_key else {}
        try:
            return self.request('POST', self.base_url + endpoint, check_status=False,
                                timeout=(10, 30), allow_redirects=False, headers=headers, **kwargs)
        except RequestError as error:
            raise SubmissionUncertain(str(error), error.status_code, error.body) from None

    def query_task(self, task_id, model, catalog=None):
        family = family_for(model, catalog)
        endpoint = '/videos/' if family in ('MiniMax-H3', GROK, 'happywan', DOCS_VIDEO_FAMILY) else '/video/generations/'
        with self.request('GET', self.base_url + endpoint + quote(str(task_id), safe=''),
                          headers={'Cache-Control': 'no-cache', 'Pragma': 'no-cache'}) as response:
            raw = self.json(response)
        status = str(extract(raw, ('status', 'state')) or 'queued').lower()
        status = {'success': 'completed', 'succeeded': 'completed', 'done': 'completed',
                  'running': 'processing', 'in_progress': 'processing', 'pending': 'queued',
                  'submitted': 'queued', 'not_start': 'queued', 'not_started': 'queued',
                  'error': 'failed', 'failure': 'failed', 'cancelled': 'failed', 'canceled': 'failed'}.get(status, status)
        if status not in {'queued', 'processing', 'completed', 'failed'}:
            raise RequestError(f'未知任务状态：{status}')
        value = extract(raw, ('progress',)) or 0
        try:
            progress = max(0, min(100, float(str(value).rstrip('%'))))
        except (TypeError, ValueError):
            progress = 0
        url = extract(raw, ('result_url', 'video_url', 'url'))
        if not url:
            url = next((obj['metadata']['url'] for obj in objects(raw)
                        if isinstance(obj.get('metadata'), dict) and obj['metadata'].get('url')), None)
        result = dict(status=status, progress=progress, result_url=url, raw=raw)
        if status == 'failed':
            failure = _reference_fetch_failure(raw)
            if failure:
                result['failure'] = failure
        return result

    def test_connection(self, uploader=None):
        """With an uploader, report both independent probes; legacy callers get a bool."""
        try:
            with self.request('GET', self.base_url + '/models', check_status=False) as response:
                ok = 200 <= response.status_code < 300
                video = dict(ok=ok, status_code=response.status_code,
                             message='视频 API 可达且模型列表请求成功' if ok else f'HTTP {response.status_code}: {self.redact(response.text)[:600]}')
        except Exception as error:
            video = dict(ok=False, status_code=getattr(error, 'status_code', None), message=self.redact(error))
        self.log(video['message'], 'success' if video['ok'] else 'error')
        if uploader is None:
            return video['ok']
        upload = uploader.test_connection()
        return dict(ok=video['ok'] and upload['ok'], video=video, upload=upload)

    def fetch_models(self):
        """Fetch and sanitize the provider model list.

        Model detail endpoints are optional on the upstream service.  A detail
        error means the endpoint is unsupported, so the current refresh stops
        probing details while retaining the already fetched list.
        """
        endpoint = self.base_url + '/models'
        with self.request('GET', endpoint, timeout=10) as response:
            payload = self.json(response)
        if _has_error_object(payload):
            raise RequestError(f'HTTP {response.status_code}: 模型列表返回错误对象')
        rows = payload.get('data') if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            raise RequestError(f'HTTP {response.status_code}: 模型列表响应必须包含 data 数组')
        if any(not isinstance(row, dict) or not isinstance(row.get('id'), str) or not row['id'].strip()
               for row in rows):
            raise RequestError(f'HTTP {response.status_code}: 模型列表包含无效条目')
        records = [_clean_model_record(row) for row in rows]

        # A provider may advertise /models while not implementing model detail
        # routes. Keep discovery bounded even when a large list is returned.
        probes = 0
        for record in records:
            if probes >= 8:
                break
            if record.get('capabilities'):
                continue
            probes += 1
            try:
                detail_response = self.request(
                    'GET', endpoint + '/' + quote(record['id'], safe=''),
                    check_status=False, timeout=10)
                try:
                    detail_payload = self.json(detail_response)
                finally:
                    detail_response.close()
            except RequestError:
                break
            if detail_response.status_code == 404 or _has_error_object(detail_payload):
                break
            detail = _detail_object(detail_payload)
            if not isinstance(detail, dict):
                break
            record.update(_clean_model_record(detail, record['id']))
        return records
