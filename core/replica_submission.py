"""One-shot replica submission, query-only recovery and automatic result saving."""
from __future__ import annotations

import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import threading
from urllib.parse import quote, urlsplit

from .api_client import ApiClient, SubmissionUncertain, _has_task_identifier, _is_definitive_precreation_rejection
from .api_errors import classify_connection_error, classify_http_error
from .http_client import Cancelled, RequestError, extract, objects
from .image_uploader import ImageUploader, upload_credentials
from .line_routing import resolve_line
from .media_transcode import (MAX_REFERENCE_BYTES, TranscodeCancelled, cleanup_transcoded_video,
                               compress_reference_video, ffmpeg_binary)
from .replica_capabilities import build_payload, capabilities_for, validate_project
from .replica_director import (compile_prompt, duration_failure_text, plan_shots, probe_duration,
                               submission_fingerprint)
from .replica_prompt import compose_prompt
from .replica_shot_flags import infer_shot_flags
from .replica_strategy import decide_shot_strategy
from .video_downloader import VideoDownloader


class ReplicaError(RuntimeError):
    """A short Chinese message that is safe to display or persist."""

    def __init__(self, message):
        super().__init__(message)
        self.message = message


def _duration_rules(caps):
    limit = caps.get('max_total_reference_seconds')
    total_limit = False
    if type(limit) in (int, float) and not isinstance(limit, bool):
        try:
            total_limit = math.isfinite(limit) and limit > 0
        except (OverflowError, ValueError):
            total_limit = False
    return bool(caps.get('reference_video_within_output') or total_limit)


def _reference_durations(path, required):
    """Probe the final temporary reference video; fail closed when required."""
    value = probe_duration(path)
    if value and value > 0:
        return [value]
    if required:
        raise ReplicaError(duration_failure_text())
    return None


def _final_video_has_audio(path):
    """Return True/False when ffprobe can determine an audio stream, else None.

    ``None`` means ffprobe itself is unavailable (not installed) or failed to
    run at all; callers should treat that as "skip the check", never as a
    missing audio track.
    """
    probe = shutil.which('ffprobe')
    if not probe:
        return None
    try:
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        result = subprocess.run(
            [probe, '-v', 'error', '-select_streams', 'a', '-show_entries', 'stream=index',
             '-of', 'csv=p=0', str(path)],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, timeout=20, creationflags=flags, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return bool((result.stdout or '').strip())


def _safe_http_message(error):
    status = getattr(error, 'status_code', None)
    if status:
        if status == 402:
            return '生成额度不足，请充值后重试'
        classification = classify_http_error(status, str(getattr(error, 'body', '') or ''), kind='video')
        if classification['category'] != 'http':
            return classification['message']
        return f'视频服务请求失败（HTTP {status}），请检查素材与参数'
    return classify_connection_error(error)['message']


def _upload_error_message(error):
    status = getattr(error, 'status_code', None)
    if status in (401, 403):
        return '参考素材上传鉴权失败，请联系维护者'
    if status == 413:
        return '参考素材超过上传上限，请压缩后重试'
    if status in (400, 415):
        return '参考素材格式未被接受，请检查文件后重试'
    if status == 429:
        return '参考素材上传被限流，请稍后重试'
    if status and status >= 500:
        return '参考素材上传服务暂时不可用，请稍后重试'
    return '参考素材上传失败，请检查网络或代理后重试'


def _generation_failure_message(payload):
    text = json.dumps(payload, ensure_ascii=False)
    classification = classify_http_error(400, text, kind='video')
    if classification['category'] != 'http':
        return classification['message']
    if any(marker in text.casefold() for marker in ('insufficient_quota', 'insufficient_user_quota', '余额不足', '额度不足')):
        return '生成额度不足，请充值后重试'
    return '视频生成失败，请检查提示词与参考素材后联系维护者'


class ReplicaApiClient(ApiClient):
    """Replica endpoints are explicit and do not change the existing video flow."""

    def create_replica(self, endpoint, payload, idempotency_key=None):
        headers = {'Idempotency-Key': str(idempotency_key)} if idempotency_key else {}
        try:
            response = self.request('POST', self.base_url + endpoint, json=payload,
                                    headers=headers,
                                    check_status=False, retry_direct=False,
                                    allow_redirects=False, timeout=(10, 30))
        except RequestError as error:
            raise SubmissionUncertain('创建结果待确认，请保留项目并核对任务', error.status_code) from None
        with response:
            try:
                raw = response.json()
            except (TypeError, ValueError):
                raw = {}
            if not isinstance(raw, dict):
                raw = {}
            # Error envelopes often have an unrelated request/error "id".
            # An explicit task_id remains useful for query-only recovery.
            task_id = extract(raw, ('task_id',))
            if task_id is None and 200 <= response.status_code < 300 and not raw.get('error'):
                task_id = extract(raw, ('id',))
            if isinstance(task_id, (str, int)) and not isinstance(task_id, bool) and str(task_id).strip():
                return str(task_id).strip()
            if ((response.status_code in (400, 422) and not _has_task_identifier(raw))
                    or _is_definitive_precreation_rejection(response.status_code, raw)):
                error = RequestError('创建请求被拒绝', response.status_code, self.redact(response.text))
                raise ReplicaError(_safe_http_message(error))
            raise SubmissionUncertain('创建结果待确认，请保留项目并核对任务', response.status_code)

    def query_replica(self, task_id, model, catalog=None):
        endpoint = capabilities_for(model, catalog)['endpoint'] + '/'
        with self.request('GET', self.base_url + endpoint + quote(str(task_id), safe=''),
                          headers={'Cache-Control': 'no-cache', 'Pragma': 'no-cache'}) as response:
            raw = self.json(response)
        status = str(extract(raw, ('status', 'state')) or '').lower()
        status = {
            'success': 'completed', 'succeeded': 'completed', 'done': 'completed',
            'running': 'processing', 'in_progress': 'processing', 'pending': 'queued',
            'submitted': 'queued', 'not_start': 'queued', 'not_started': 'queued',
            'error': 'failed', 'failure': 'failed', 'cancelled': 'failed', 'canceled': 'failed',
        }.get(status, status)
        if status not in ('queued', 'processing', 'completed', 'failed'):
            raise ReplicaError('任务状态暂未确认，已保留任务编号，将继续查询')
        progress = extract(raw, ('progress',)) or 0
        try:
            progress = max(0, min(100, float(str(progress).rstrip('%'))))
        except (ValueError, TypeError):
            progress = 0
        result_url = extract(raw, ('result_url', 'video_url', 'url'))
        if not result_url:
            result_url = next((item['metadata']['url'] for item in objects(raw)
                               if isinstance(item.get('metadata'), dict) and item['metadata'].get('url')), '')
        if result_url and (not isinstance(result_url, str) or urlsplit(result_url).scheme not in ('http', 'https')
                           or not urlsplit(result_url).hostname):
            result_url = ''
        return dict(status=status, progress=progress, result_url=result_url,
                    error=_generation_failure_message(raw) if status == 'failed' else '')


class ReplicaService:
    def __init__(self, config_manager, repository, catalog=None, *, api_client_factory=None,
                 uploader_factory=None, downloader_factory=None, log=None):
        self.config_manager = config_manager
        self.repository = repository
        self.catalog = catalog
        self.api_client_factory = api_client_factory or ReplicaApiClient
        self.uploader_factory = uploader_factory or ImageUploader
        self.downloader_factory = downloader_factory or VideoDownloader
        self.log = log
        self._poll_locks = {}
        self._lock = threading.Lock()

    def _config(self):
        return getattr(self.config_manager, 'config', self.config_manager)

    def _safe_log(self, message, level='info'):
        if not callable(self.log):
            return
        config = self._config().get('api', {})
        for key in ('api_key', 'upload_api_key'):
            secret = str(config.get(key) or '')
            if secret:
                message = str(message).replace(secret, '[REDACTED]')
        message = re.sub(r'https?://\S+', '[地址已隐藏]', str(message))
        self.log(message, level)

    def _update(self, project_id, on_progress=None, *, _claim_token=None, **fields):
        record = self.repository.update(project_id, _internal=True, _claim_token=_claim_token, **fields)
        if callable(on_progress):
            on_progress(record)
        return record

    def _client(self):
        line = resolve_line(self._config(), 'video')
        return self.api_client_factory(base_url=line['base_url'], api_key=line['api_key'], log=self._safe_log,
                                       log_secrets=(line.get('upload_api_key', ''),))

    @staticmethod
    def _check(check_cancel):
        if callable(check_cancel):
            check_cancel()

    def submit(self, project_id, check_cancel=None, on_progress=None,
               shot_index=None, start=None, skill_text=''):
        if shot_index is not None:
            return self.submit_shots(project_id, check_cancel, on_progress, skill_text=skill_text)
        project = self.repository.get(project_id)
        if project is None:
            raise ReplicaError('复刻项目不存在，请刷新列表')
        if project['task_id'] or project['status'] not in ('draft', 'failed'):
            return project
        try:
            validate_project(project, self.catalog, check_files=True)
        except ValueError as error:
            raise ReplicaError(str(error)) from None
        line = resolve_line(self._config(), 'video')
        if not str(line.get('api_key') or '').strip():
            raise ReplicaError('请先在设置中填写 API Key')
        upload_url, upload_key = upload_credentials(self._config().get('api', {}))
        if not upload_key:
            raise ReplicaError('内置上传凭据缺失，请联系维护者')
        token = self.repository.claim_submission(project_id)
        if token is None:
            return self.repository.get(project_id)
        if callable(on_progress):
            on_progress(self.repository.get(project_id))
        uploader, client, compressed = None, None, None
        creation_started = False
        try:
            # The claimed row is immutable to form edits. Read it again so an
            # edit saved between the initial validation and claim is respected.
            project = self.repository.get(project_id)
            validate_project(project, self.catalog, check_files=True)
            # 技能指令计入提示词上限：上传素材前预检，避免超限时白传后置失败。
            try:
                compile_prompt(project['prompt'], len(project['product_images']), project['model'],
                               skill_text=skill_text)
            except ValueError as error:
                raise ReplicaError(str(error)) from None
            self._check(check_cancel)
            caps = capabilities_for(project['model'], self.catalog)
            video = self.repository.copy_media(project_id, project['reference_video_path'], 'video')
            images = [self.repository.copy_media(project_id, path, 'image') for path in project['product_images']]
            self._update(project_id, on_progress, _claim_token=token, reference_video_path=video, product_images=images)
            duration = probe_duration(video) or float(project['duration'])
            if duration <= 0.0:
                raise ReplicaError('REFERENCE_UNRESOLVED: 参考素材无法解析，请更换文件')
            uploader = self.uploader_factory(upload_url=upload_url, api_key=upload_key,
                                             check_cancel=check_cancel, log=self._safe_log)
            upload_video = video
            if Path(video).stat().st_size > MAX_REFERENCE_BYTES:
                self._update(project_id, on_progress, _claim_token=token, error='正在压缩参考视频')
                cancel_event = _CancellationEvent(check_cancel)
                try:
                    compressed, _, _ = compress_reference_video(video, cancel_event=cancel_event)
                except (ValueError, RuntimeError) as error:
                    raise ReplicaError(str(error)) from None
                upload_video = compressed
            # 最终临时文件（含压缩产物）再次探测：声明了时长规则的模型读不到时长时
            # 与预检同策略拒绝，不静默放行。
            video_durations = _reference_durations(upload_video, True) if _duration_rules(caps) else None
            video_url = uploader.upload_file(upload_video, kind='videos')
            self._update(project_id, on_progress, _claim_token=token, last_progress=5, error='正在上传商品图')
            image_urls = []
            for index, path in enumerate(images):
                self._check(check_cancel)
                url = uploader.upload_image(path)
                if not url:
                    raise ReplicaError('商品图上传失败，请重新选择素材后重试')
                image_urls.append(url)
                self._update(project_id, on_progress, _claim_token=token, last_progress=5 + 10 * (index + 1) / len(images))
            self._check(check_cancel)
            prompt = compile_prompt(project['prompt'], len(images), project['model'],
                                    skill_text=skill_text)
            params = dict(duration=project['duration'], aspect_ratio=project['ratio'],
                          resolution=project['resolution'], generate_audio=False)
            endpoint, payload = build_payload(project['model'], prompt, image_urls, [video_url], params, self.catalog,
                                              video_durations=video_durations)
            client = self._client()
            self._check(check_cancel)
            if not self.repository.begin_creation(project_id, token):
                return self.repository.get(project_id)
            creation_started = True
            if callable(on_progress):
                on_progress(self.repository.get(project_id))
            receipt = submission_fingerprint(project_id, project['model'], prompt,
                                             image_urls, video_url)
            task_id = client.create_replica(endpoint, payload, idempotency_key=receipt)
            if not task_id or not str(task_id).strip():
                raise ReplicaError('RECEIPT_MISMATCH: 提交回执与远端不一致，请人工核对')
            record = self.repository.record_task(project_id, token, task_id)
            if callable(on_progress):
                on_progress(record)
            return record
        except (Cancelled, TranscodeCancelled):
            if creation_started:
                return self._update(project_id, on_progress, _claim_token=token, status='uncertain', error='创建结果待确认，请保留项目并核对任务')
            return self._update(project_id, on_progress, _claim_token=token, status='draft', error='素材处理已中止，可以继续制作')
        except SubmissionUncertain:
            return self._update(project_id, on_progress, _claim_token=token, status='uncertain', error='SUBMISSION_UNKNOWN: 提交结果待确认，请保留项目并核对任务')
        except Exception as error:
            if creation_started and not isinstance(error, ReplicaError):
                return self._update(project_id, on_progress, _claim_token=token, status='uncertain', error='创建结果待确认，请保留项目并联系维护者核对任务')
            if isinstance(error, (ReplicaError, ValueError)):
                message = str(error)
            elif isinstance(error, RequestError):
                message = _upload_error_message(error)
            elif isinstance(error, OSError):
                message = '项目素材保存失败，请检查磁盘空间与目录权限'
            else:
                message = '参考素材处理失败，请检查文件后重试'
            return self._update(project_id, on_progress, _claim_token=token, status='failed', error=message)
        finally:
            if compressed:
                cleanup_transcoded_video(compressed)
            if uploader is not None:
                uploader.close()
            if client is not None:
                client.close()

    def submit_shots(self, project_id, check_cancel=None, on_progress=None, skill_text=''):
        project = self.repository.get(project_id)
        if project is None:
            raise ReplicaError('复刻项目不存在，请刷新列表')
        try:
            validate_project(project, self.catalog, check_files=True)
        except ValueError as error:
            raise ReplicaError(str(error)) from None
        line = resolve_line(self._config(), 'video')
        if not str(line.get('api_key') or '').strip():
            raise ReplicaError('请先在设置中填写 API Key')
        upload_url, upload_key = upload_credentials(self._config().get('api', {}))
        if not upload_key:
            raise ReplicaError('内置上传凭据缺失，请联系维护者')
        uploader, client, compressed = None, None, None
        try:
            self._check(check_cancel)
            caps = capabilities_for(project['model'], self.catalog)
            video = self.repository.copy_media(project_id, project['reference_video_path'], 'video')
            images = [self.repository.copy_media(project_id, path, 'image') for path in project['product_images']]
            project = self._update(project_id, on_progress, reference_video_path=video, product_images=images)
            duration = probe_duration(video) or float(project['duration'])
            if duration <= 0.0:
                raise ReplicaError('REFERENCE_UNRESOLVED: 参考素材无法解析，请更换文件')
            shots = plan_shots(duration)
            # 技能指令计入提示词上限：在上传/建任务之前校验，超限直接中文报错。
            try:
                for shot in shots:
                    compile_prompt(project['prompt'], len(images), project['model'],
                                   shot=dict(index=shot.get('index', shot.get('shot_index', 1)),
                                             start=shot['start'], duration=shot['duration']),
                                   shot_count=len(shots), skill_text=skill_text)
            except ValueError as error:
                raise ReplicaError(str(error)) from None
            self.repository.replace_shots(project_id, shots)
            if callable(on_progress):
                on_progress(self._project_with_shots(project_id))
            uploader = self.uploader_factory(upload_url=upload_url, api_key=upload_key,
                                             check_cancel=check_cancel, log=self._safe_log)
            upload_video = video
            if Path(video).stat().st_size > MAX_REFERENCE_BYTES:
                cancel_event = _CancellationEvent(check_cancel)
                try:
                    compressed, _, _ = compress_reference_video(video, cancel_event=cancel_event)
                except (ValueError, RuntimeError) as error:
                    raise ReplicaError(str(error)) from None
                upload_video = compressed
            self._check(check_cancel)
            video_durations = _reference_durations(upload_video, True) if _duration_rules(caps) else None
            video_url = uploader.upload_file(upload_video, kind='videos')
            image_urls = []
            for path in images:
                self._check(check_cancel)
                url = uploader.upload_image(path)
                if not url:
                    raise ReplicaError('商品图上传失败，请重新选择素材后重试')
                image_urls.append(url)
            client = self._client()
            supports_video_ref = caps.get('max_videos', 0) > 0
            shot_rows = self.repository.list_shots(project_id)
            for idx, shot in enumerate(shot_rows):
                self._check(check_cancel)
                if not self.repository.claim_shot(project_id, shot['shot_index']):
                    continue
                try:
                    shot_fields = dict(index=shot['shot_index'], start=shot['start'],
                                       duration=shot['duration'])
                    is_last = idx == len(shot_rows) - 1
                    flags = infer_shot_flags(shot_fields, product_image_count=len(images),
                                              is_last=is_last, duration=shot['duration'])
                    try:
                        decision = decide_shot_strategy(
                            shot_fields, product_changed=flags['product_changed'],
                            video_reference=supports_video_ref,
                            is_end_card=flags['is_end_card'], is_static=flags['is_static'])
                    except ValueError as error:
                        if str(error) == 'FIRST_LAST_FRAME_REQUIRED':
                            raise ReplicaError('该模型不支持视频参考，需要首帧和尾帧成对上传') from None
                        raise
                    strategy = decision['strategy']
                    if strategy in ('local-composite', 'reuse-media-cut'):
                        self._safe_log(f"分段{shot['shot_index']}采用本地策略: {strategy}", 'info')
                        self.repository.update_shot(project_id, shot['shot_index'], status='succeeded',
                                                    result_path='', error='')
                    else:
                        prompt = compile_prompt(project['prompt'], len(images), project['model'],
                                                shot=dict(index=shot['shot_index'], start=shot['start'],
                                                          duration=shot['duration']),
                                                shot_count=len(shot_rows), skill_text=skill_text)
                        params = dict(duration=project['duration'], aspect_ratio=project['ratio'],
                                      resolution=project['resolution'], generate_audio=False)
                        endpoint, payload = build_payload(project['model'], prompt, image_urls, [video_url], params,
                                                          self.catalog, video_durations=video_durations)
                        receipt = submission_fingerprint(project_id, project['model'], prompt, image_urls, video_url,
                                                         shot_index=shot['shot_index'])
                        task_id = client.create_replica(endpoint, payload, idempotency_key=receipt)
                        if not task_id or not str(task_id).strip():
                            raise ReplicaError('RECEIPT_MISMATCH: 提交回执与远端不一致，请人工核对')
                        self.repository.record_shot_task(project_id, shot['shot_index'], task_id)
                except (Cancelled, TranscodeCancelled):
                    raise
                except SubmissionUncertain:
                    self.repository.update_shot(project_id, shot['shot_index'], status='uncertain',
                                                error='SUBMISSION_UNKNOWN: 提交结果待确认，请保留项目并核对任务')
                except Exception as error:
                    if isinstance(error, (ReplicaError, ValueError)):
                        message = str(error)
                    elif isinstance(error, RequestError):
                        message = _upload_error_message(error)
                    else:
                        message = '视频生成失败，请检查提示词与参考素材后联系维护者'
                    self.repository.update_shot(project_id, shot['shot_index'], status='failed', error=message)
                if callable(on_progress):
                    on_progress(self._project_with_shots(project_id))
        except (Cancelled, TranscodeCancelled):
            return self._project_with_shots(project_id)
        finally:
            if compressed:
                cleanup_transcoded_video(compressed)
            if uploader is not None:
                uploader.close()
            if client is not None:
                client.close()
        self._update(project_id, on_progress, status='queued', last_progress=0, error='')
        return self._project_with_shots(project_id)

    def _merge_shots(self, project_id, paths):
        """Concatenate finished shot files into final.mp4 without re-encoding.

        Segments are preserved on any failure so the caller can retry the
        merge or inspect the individual files.
        """
        if not paths or any(not path or not Path(path).is_file() for path in paths):
            raise ReplicaError('分段结果缺失，无法合并，已保留分段文件')
        executable = ffmpeg_binary()
        if not executable:
            raise ReplicaError('本机无法合并分段，请安装 ffmpeg 后重试，已保留分段文件')
        folder = self.repository.project_dir(project_id)
        folder.mkdir(parents=True, exist_ok=True)
        final_path = folder / 'final.mp4'
        list_file = folder / '.concat-list.txt'
        try:
            with list_file.open('w', encoding='utf-8') as stream:
                for path in paths:
                    resolved = Path(path).resolve().as_posix()
                    if "'" in resolved:
                        raise ReplicaError('分段文件路径包含单引号，无法安全处理')
                    stream.write("file '" + resolved + "'\n")
            flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
            command = [executable, '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
                      '-f', 'concat', '-safe', '0', '-i', str(list_file), '-c', 'copy', str(final_path)]
            result = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.PIPE, timeout=600, creationflags=flags)
            if result.returncode != 0 or not final_path.is_file() or final_path.stat().st_size <= 0:
                final_path.unlink(missing_ok=True)
                raise ReplicaError('DELIVERY_VISUAL_UNPROVEN: 成片画面未通过核对，已保留分段')
        finally:
            list_file.unlink(missing_ok=True)
        has_audio = _final_video_has_audio(final_path)
        if has_audio is False:
            final_path.unlink(missing_ok=True)
            raise ReplicaError('AUDIO_MISSING: 成片缺少音频，已保留分段')
        if has_audio is None:
            self._safe_log('未检测到 ffprobe，跳过音频验收', level='info')
        return str(final_path)

    def refresh_shot_progress(self, project_id, check_cancel=None, on_progress=None):
        """Query every unresolved shot once, save finished segments, and merge when all succeed.

        Never re-submits a shot: a failed shot stays failed with a Chinese
        error message, and its sibling shots are left untouched.
        """
        with self._lock:
            lock = self._poll_locks.setdefault('shots:' + str(project_id), threading.Lock())
        if not lock.acquire(blocking=False):
            return self._project_with_shots(project_id)
        client = None
        try:
            project = self.repository.get(project_id)
            if project is None:
                raise ReplicaError('复刻项目不存在，请刷新列表')
            shots = self.repository.list_shots(project_id)
            if not shots:
                return self._project_with_shots(project_id)
            if project['status'] in ('succeeded', 'failed', 'cancelled'):
                return self._project_with_shots(project_id)
            self._check(check_cancel)
            client = self._client()
            all_terminal = True
            any_failed = False
            for shot in shots:
                self._check(check_cancel)
                if shot['status'] in ('succeeded', 'failed'):
                    any_failed = any_failed or shot['status'] == 'failed'
                    continue
                if not shot['task_id']:
                    all_terminal = False
                    continue
                try:
                    result = client.query_replica(shot['task_id'], project['model'], self.catalog)
                except Exception:
                    self.repository.update_shot(
                        project_id, shot['shot_index'],
                        error='REMOTE_UNKNOWN: 任务状态暂未确认，已保留任务编号，将继续查询')
                    all_terminal = False
                    continue
                status = result.get('status')
                if status in ('queued', 'processing'):
                    self.repository.update_shot(project_id, shot['shot_index'], status=status, error='')
                    all_terminal = False
                    continue
                if status == 'failed':
                    any_failed = True
                    self.repository.update_shot(
                        project_id, shot['shot_index'], status='failed',
                        error=result.get('error') or '视频生成失败，请检查提示词和参考物料是否合规')
                    continue
                if status != 'completed':
                    all_terminal = False
                    continue
                result_url = result.get('result_url')
                if not result_url:
                    all_terminal = False
                    continue
                self.repository.update_shot(project_id, shot['shot_index'], status='processing',
                                            error='正在自动保存分段结果')
                self._check(check_cancel)
                downloader = self.downloader_factory(check_cancel=check_cancel, log=self._safe_log)
                try:
                    path = downloader.download_video(
                        result_url, self.repository.project_dir(project_id),
                        "shot-" + str(shot['shot_index']) + ".mp4",
                        generation_key=['replica-shot', project_id, shot['task_id']])
                except Cancelled:
                    raise
                except Exception:
                    self.repository.update_shot(
                        project_id, shot['shot_index'],
                        error='分段结果下载失败，已保留任务编号，将继续尝试保存')
                    all_terminal = False
                    continue
                finally:
                    downloader.close()
                self.repository.update_shot(project_id, shot['shot_index'], status='succeeded',
                                            result_path=path, error='')
                if callable(on_progress):
                    on_progress(self._project_with_shots(project_id))
            shots = self.repository.list_shots(project_id)
            total = len(shots)
            succeeded = [shot for shot in shots if shot['status'] == 'succeeded']
            progress = round(100 * len(succeeded) / total) if total else 0
            if total and len(succeeded) == total:
                ordered = [shot['result_path'] for shot in sorted(shots, key=lambda shot: shot['shot_index'])]
                try:
                    final_path = self._merge_shots(project_id, ordered)
                except ReplicaError as error:
                    return self._update(project_id, on_progress, status='failed',
                                        last_progress=progress, error=str(error))
                return self._update(project_id, on_progress, status='succeeded', result_path=final_path,
                                    last_progress=100, error='')
            if any_failed and all_terminal:
                return self._update(project_id, on_progress, status='failed', last_progress=progress,
                                    error='部分镜头生成失败，请检查提示词和参考物料是否合规')
            return self._update(project_id, on_progress, status='processing', last_progress=progress, error='')
        except Cancelled:
            return self._project_with_shots(project_id)
        except Exception as error:
            message = str(error) if isinstance(error, ReplicaError) else _safe_http_message(error)
            return self._update(project_id, on_progress, error=message)
        finally:
            if client is not None:
                client.close()
            lock.release()

    def _project_with_shots(self, project_id):
        record = self.repository.get(project_id)
        if record is not None:
            record = dict(record)
            record['shots'] = self.repository.list_shots(project_id)
        return record

    def poll(self, project_id, check_cancel=None, on_progress=None):
        with self._lock:
            lock = self._poll_locks.setdefault(str(project_id), threading.Lock())
        if not lock.acquire(blocking=False):
            return self.repository.get(project_id)
        client = downloader = None
        try:
            project = self.repository.get(project_id)
            if project is None:
                raise ReplicaError('复刻项目不存在，请刷新列表')
            if not project['task_id'] or project['status'] in ('succeeded', 'failed'):
                return project
            self._check(check_cancel)
            if project['status'] == 'saving' and project.get('result_url'):
                result = dict(status='completed', result_url=project['result_url'])
            else:
                client = self._client()
                result = client.query_replica(project['task_id'], project['model'], self.catalog)
            status = result.get('status')
            if status in ('queued', 'processing'):
                return self._update(project_id, on_progress, status=status, last_progress=result.get('progress', 0), error='')
            if status == 'failed':
                return self._update(project_id, on_progress, status='failed',
                                    error=result.get('error') or '视频生成失败，请检查提示词和参考物料是否合规')
            if status != 'completed':
                return self._update(project_id, on_progress, error='任务状态暂未确认，已保留任务编号，将继续查询')
            result_url = result.get('result_url') or project.get('result_url')
            if not result_url:
                return self._update(project_id, on_progress, error='视频已生成，结果地址尚未就绪，将继续查询')
            self._update(project_id, on_progress, status='saving', result_url=result_url, last_progress=100, error='正在自动保存结果')
            self._check(check_cancel)
            # Output links are public/signed media links. Never attach generation credentials.
            downloader = self.downloader_factory(check_cancel=check_cancel, log=self._safe_log)
            result_path = downloader.download_video(result_url, self.repository.project_dir(project_id), '复刻结果.mp4',
                                                    generation_key=['replica', project_id, project['task_id']])
            return self._update(project_id, on_progress, status='succeeded', result_path=result_path, error='', last_progress=100)
        except Cancelled:
            return self.repository.get(project_id)
        except Exception as error:
            record = self.repository.get(project_id)
            if record is None:
                return None
            if record['status'] == 'saving':
                message = '结果自动保存失败，已保留任务编号，将继续尝试保存'
                # An expired signed link is refreshed by a later query.
                if getattr(error, 'status_code', None) in (401, 403, 404, 410):
                    self._update(project_id, result_url='')
            elif isinstance(error, ReplicaError):
                message = str(error)
            else:
                message = _safe_http_message(error)
            return self._update(project_id, on_progress, error=message)
        finally:
            if client is not None:
                client.close()
            if downloader is not None:
                downloader.close()
            lock.release()

    def recover(self):
        return self.repository.recover_interrupted()

    def resume(self, project_id, check_cancel=None, on_progress=None):
        return self.poll(project_id, check_cancel, on_progress)

    def close(self):
        """Clients belong to worker calls and are closed by their finally blocks."""


class _CancellationEvent:
    def __init__(self, check_cancel):
        self.check_cancel = check_cancel

    def is_set(self):
        if callable(self.check_cancel):
            try:
                self.check_cancel()
            except Cancelled:
                return True
        return False




