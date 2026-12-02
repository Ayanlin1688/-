# -*- coding: utf-8 -*-
path1 = "core/replica_submission.py"
text = open(path1, encoding="utf-8").read()

old1 = "        except SubmissionUncertain:\n            return self._update(project_id, on_progress, _claim_token=token, status='uncertain', error='创建结果待确认，请保留项目并联系维护者核对任务')"
new1 = "        except SubmissionUncertain:\n            return self._update(project_id, on_progress, _claim_token=token, status='uncertain', error='SUBMISSION_UNKNOWN: 提交结果待确认，请保留项目并核对任务')"
c1 = text.count(old1)
print("c1=" + str(c1))
if c1 == 1:
    text = text.replace(old1, new1)

old2 = "                except SubmissionUncertain:\n                    self.repository.update_shot(project_id, shot['shot_index'], status='uncertain',\n                                                error='创建结果待确认，请保留项目并联系维护者核对任务')"
new2 = "                except SubmissionUncertain:\n                    self.repository.update_shot(project_id, shot['shot_index'], status='uncertain',\n                                                error='SUBMISSION_UNKNOWN: 提交结果待确认，请保留项目并核对任务')"
c2 = text.count(old2)
print("c2=" + str(c2))
if c2 == 1:
    text = text.replace(old2, new2)

old3 = "                try:\n                    result = client.query_replica(shot['task_id'], project['model'], self.catalog)\n                except Exception as error:\n                    message = str(error) if isinstance(error, ReplicaError) else _safe_http_message(error)\n                    self.repository.update_shot(project_id, shot['shot_index'], error=message)\n                    all_terminal = False\n                    continue"
new3 = "                try:\n                    result = client.query_replica(shot['task_id'], project['model'], self.catalog)\n                except Exception:\n                    self.repository.update_shot(\n                        project_id, shot['shot_index'],\n                        error='REMOTE_UNKNOWN: 任务状态暂未确认，已保留任务编号，将继续查询')\n                    all_terminal = False\n                    continue"
c3 = text.count(old3)
print("c3=" + str(c3))
if c3 == 1:
    text = text.replace(old3, new3)

old4 = "            if result.returncode != 0 or not final_path.is_file() or final_path.stat().st_size <= 0:\n                final_path.unlink(missing_ok=True)\n                raise ReplicaError('分段合并失败，已保留分段文件，请联系维护者核对')"
new4 = "            if result.returncode != 0 or not final_path.is_file() or final_path.stat().st_size <= 0:\n                final_path.unlink(missing_ok=True)\n                raise ReplicaError('DELIVERY_VISUAL_UNPROVEN: 成片画面未通过核对，已保留分段')"
c4 = text.count(old4)
print("c4=" + str(c4))
if c4 == 1:
    text = text.replace(old4, new4)

if c1 == 1 and c2 == 1 and c3 == 1 and c4 == 1:
    open(path1, "w", encoding="utf-8", newline="\n").write(text)
    print("PATCHED_OK")
else:
    print("NOT_PATCHED - counts mismatch")
