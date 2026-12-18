"""English labels for the native reference-video project workspace."""

ZH_EN = {
    '爆款复刻': 'Video replica',
    '默认 replica-hypit': 'Default replica-hypit',
    '不使用技能': 'No skill',
    '暂无技能': 'No skills available',
    '上传参考视频与商品图，用你的要求制作复刻视频。':
        'Use a reference video, product photos and your instructions to create a product video.',
    '上传素材中': 'Uploading references',
    '正在提交': 'Submitting',
    '保存结果中': 'Saving result',
    '等待确认': 'Awaiting confirmation',
    '操作失败，请检查素材与连接后重试': 'Operation failed. Check the references and connection, then try again.',
    '选择或拖入一个参考视频': 'Choose or drop one reference video',
    '时长读取中': 'Reading duration',
    '分辨率读取中': 'Reading resolution',
    '时长暂不可用': 'Duration unavailable',
    '分辨率暂不可用': 'Resolution unavailable',
    '预览暂不可用，可通过打开文件查看': 'Preview unavailable. Open the file in your media player.',
    '未命名复刻项目': 'Untitled replica project',
    '尚未选择模型': 'No model selected',
    '请先选择复刻模型': 'Select a replica model first',
    '选择模型后可选': 'Select a model first',
    '继续制作': 'Continue',
    '新建复刻项目': 'New replica project',
    '搜索项目': 'Search projects',
    '搜索项目名称与创作要求': 'Search project names and instructions',
    '导入参考视频与商品图片，生成复刻视频':
        'Import a reference video and product photos to create a replica video.',
    '模型版本': 'Model version',
    '成功率 {rate}': 'Success rate {rate}',
    '选择模型后显示本地任务成功率': 'Select a model to see its local task success rate',
    '无法读取本地任务记录': 'Unable to read local task records',
    '暂无本地完成记录': 'No completed local tasks yet',
    '基于本地 {total} 个已完成任务，其中成功 {successes} 个':
        'Based on {total} completed local tasks, {successes} succeeded',
    '处理中 · 正在获取 {model} 生成结果': 'Processing · Fetching the {model} result',
    '正在上传复刻素材': 'Uploading replica references',
    '正在提交复刻任务': 'Submitting the replica task',
    '生成任务': 'generation task',
    '图片 {count}/6': 'Photos {count}/6',
    '已用时间 {elapsed}    后台更新于 {updated}':
        'Elapsed {elapsed}    Updated in background at {updated}',
    '失联前的远端请求仍需核对': 'The remote request from before disconnection still needs review',
    '作业已取消': 'Job cancelled',
    '全部状态': 'All statuses',
    '还没有复刻项目，点击新建开始制作。': 'No replica projects yet. Create a project to get started.',
    '返回项目': 'Back to projects',
    '项目标题': 'Project title',
    '保存项目': 'Save project',
    '素材': 'References',
    '指令': 'Instructions',
    '选择参考视频': 'Choose reference video',
    '视频单个最多200MB，超过48MB会自动压缩后上传。':
        'Videos can be up to 200 MB. Files over 48 MB are compressed before uploading.',
    '添加商品图': 'Add product photos',
    '复刻要求': 'Replica instructions',
    '描述商品替换、镜头、动作与节奏要求。':
        'Describe the product replacement, camera work, movement and pacing.',
    '项目备注（可选）': 'Project notes (optional)',
    '生成结果': 'Result',
    '生成完成后在这里预览': 'Your completed video will appear here',
    '结果会自动保存到项目目录，可打开文件或复制结果链接。':
        'Results are saved automatically in the project folder. Open the file or copy its link.',
    '模型与参数': 'Model and parameters',
    '仅显示支持视频参考的可用模型。': 'Available models with video reference support are shown.',
    '参考视频时长按秒额外计费':
        'Additional charges apply per second based on total reference video duration.',
    '提交结果待确认，请保留项目并核对任务':
        'Submission is awaiting confirmation. Keep the project and check the task.',
    '任务状态暂未确认，已保留任务编号，将继续查询':
        'Task status is not confirmed yet. The task ID is preserved and will keep being checked.',
    '提交回执与远端不一致，请人工核对':
        'The submission receipt does not match the remote record. Check it manually.',
    '参考素材无法解析，请更换文件': 'The reference media could not be resolved. Choose another file.',
    '参考画面未通过核对': 'The reference frames did not pass verification.',
    '成片画面未通过核对，已保留分段':
        'The output frames did not pass verification. The segments are preserved.',
    '成片缺少音频，已保留分段': 'The output has no audio. The segments are preserved.',
    '复刻任务失败，请稍后重试': 'Replica task failed. Try again later.',
    '参考素材（图片+视频+音频）合计最多 {limit} 个，当前为 {total} 个':
        'Reference media (images + videos + audios) is limited to {limit}; currently {total}.',
    '每段参考视频时长不能超过本次输出时长（{duration} 秒），当前参考视频为 {seconds:g} 秒':
        'Each reference video must not exceed the output duration ({duration}s); current reference is {seconds:g}s.',
    '{model} 参考素材（图片+视频+音频）合计最多 {limit} 个，当前为 {total} 个':
        '{model}: reference media (images + videos + audios) is limited to {limit}; currently {total}.',
    '{model} 每段参考视频时长不能超过本次输出时长（{duration} 秒），当前参考视频为 {seconds} 秒':
        '{model}: each reference video must not exceed the output duration ({duration}s); current reference is {seconds}s.',
    '参考视频合计时长不能超过 {limit} 秒（当前 {total} 秒）':
        'Total reference video duration must not exceed {limit}s (currently {total}s).',
    '无法读取参考视频时长，未能校验时长限制，请更换参考视频后重试':
        'Unable to read the reference video duration, so the duration limit could not be checked. Choose another reference video and try again.',
    '本机缺少视频时长检测组件（ffmpeg/ffprobe），请安装后重试或更换参考视频':
        'Video duration detection is unavailable because ffmpeg/ffprobe is missing. Install it and try again, or choose another reference video.',
    '暂无支持视频参考的可用模型，请先到设置同步模型目录。':
        'No video reference models are available. Sync the model catalog in Settings.',
    '该模型暂不可提交，请同步模型目录。': 'This model cannot be submitted. Sync the model catalog.',
    '该模型已不再支持，请重新选择模型': 'This model is no longer supported. Choose another model.',
    '项目不存在，请刷新列表': 'Project not found. Refresh the list.',
    '项目正在处理中，请稍后再删除': 'This project is being processed. Try deleting it later.',
    '删除复刻项目': 'Delete replica project',
    '确定删除这个项目及项目内的副本和结果吗？外部原素材会保留。':
        'Delete this project, its copied references and its results? External source files are preserved.',
    '每个项目请选择一个参考视频': 'Choose one reference video per project.',
    '商品图最多6张，请先移除多余图片': 'A project supports up to 6 product photos. Remove extra photos first.',
    '商品图无法读取，请选择有效图片': 'This product photo cannot be read. Choose a valid image.',
    '商品图不能超过20MB': 'Product photos cannot exceed 20 MB.',
    '商品图（{count}/6），按顺序引用为 @图片N': 'Product photos ({count}/6), referenced in order as @图片N',
    '已超过该模型上限，请缩短复刻要求': 'This model’s prompt limit has been exceeded. Shorten the instructions.',
    '任务 ID': 'Task ID',
    '无法打开结果文件，请检查系统默认播放器': 'Unable to open the result. Check your default media player.',
    '结果文件尚未保存完成': 'The result file has not finished saving.',
    '项目恢复失败，请刷新后重试': 'Unable to restore projects. Refresh and try again.',
    '导入参考视频和商品图片，选择模型生成复刻视频':
        'Import a reference video and product photos, then choose a model to create a replica video.',
    '复刻任务历史': 'Replica task history',
    '查看所有项目的任务和生成记录，包含已归档项目。':
        'View tasks and generation records for all projects, including archived projects.',
    '搜索项目名称或任务 ID': 'Search project names or task IDs',
    '全部': 'All',
    '进行中': 'In progress',
    '已完成': 'Completed',
    '失败': 'Failed',
    '已取消': 'Cancelled',
    '待核对': 'Needs review',
    '暂无任务 ID': 'No task ID',
    '作业已完成': 'Job completed',
    '正在获取生成结果': 'Fetching the generation result',
    '暂无运行消息': 'No runtime message',
    'ID': 'ID',
    '打开复刻项目': 'Open replica project',
    '运行日志': 'Run log',
    '下载结果视频': 'Download result video',
    '下载完成': 'Download complete',
    '结果视频已保存': 'The result video was saved.',
    '结果下载地址暂不可用': 'The result download address is unavailable.',
    '归档项目': 'Archive project',
    '恢复项目': 'Restore project',
    '归档后项目会从当前列表隐藏，但仍可在复刻任务历史中恢复。':
        'The project will be hidden from the current list and can be restored from replica task history.',
    '项目正在处理中，请稍后再归档': 'This project is still processing. Try archiving it later.',
    '暂无运行日志，任务状态会在后台继续刷新。':
        'No runtime log is available. The task status will continue to refresh in the background.',
    '检查运行状态': 'Check task status',
    '取消作业': 'Cancel job',
    '当前项目还没有可检查的作业': 'This project has no task to check yet.',
    '本地作业已取消': 'The local job was cancelled.',
}
