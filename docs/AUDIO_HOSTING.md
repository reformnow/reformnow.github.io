# 博客音频托管（Internet Archive）

GitHub Pages 不再存放 MP3。所有文章音频都上传到 Internet Archive 的一个 item：

- Item: `reformnow-audio`
- 下载地址前缀: `https://archive.org/download/reformnow-audio/`
- 单篇英文/中文音频:
  - `https://archive.org/download/reformnow-audio/<slug>_en.mp3`
  - `https://archive.org/download/reformnow-audio/<slug>_zh.mp3`
- 希腊文示例音频: `https://archive.org/download/reformnow-audio/john_3_16_greek.mp3`

`_config.yml` 中的 `audio_base` 指向这个前缀，`_layouts/post.html` 会自动拼接文件名。
把 `audio_base` 留空即可回退到本地 `assets/audio/posts/`。

音频文件已被 `.gitignore` 和 Jekyll 的 `exclude` 排除，因此：

- 不会进入 Git 仓库；
- 不会进入 GitHub Pages 的发布产物；
- 本地生成后仍可直接预览（如果 `audio_base` 留空）。

## 一次性配置

1. 注册/登录 <https://archive.org/>。
2. 打开 <https://archive.org/account/s3.php>，生成 S3 keys。
3. 二选一：

   **本地运行（推荐首次使用）**
   ```bash
   pip install -r tools/requirements-audio.txt
   ia configure            # 输入 archive.org 邮箱和密码
   python tools/ia_audio.py sync
   ```
   `ia configure` 会把 S3 keys 写到 `~/.config/internetarchive/ia.ini`。

   **GitHub Actions**
   在仓库 Settings → Secrets and variables → Actions 中添加：
   - `IA_ACCESS_KEY_ID`
   - `IA_SECRET_ACCESS_KEY`

   **首次上传建议在本地完成**：CI 的 checkout 里没有 MP3（它们不在 Git 中），
   所以 CI 只能重新合成全部音频后再上传。本地已有完整音频（`assets/audio/`，
   备份在 `../reformnow-audio-backup`），执行一次 `python tools/ia_audio.py sync`
   即可，速度快得多。完成首次上传后，后续增量更新交给 Actions。

   如果确实想完全交给 CI，添加 secrets 后手动触发
   `Sync audio to Internet Archive`，勾选 `force_generate` 全量重合成并上传
   （耗时较长，注意 runner 的 330 分钟上限）。

## 日常流程

1. 修改文章内容。
2. `python tools/generate_tts.py` 只重新生成内容变化的音频（依据
   `tools/.tts_hashes.json` 的内容哈希）。
3. `python tools/ia_audio.py sync` 上传新增/变化的文件；已存在且 MD5 一致的文件会跳过。
4. `python tools/ia_audio.py status` 对比本地和 archive.org 上的文件。

如果直接 push 包含 `_posts/**` 的提交，`audio.yml` 会自动完成第 2–3 步，并提交更新后的
`tools/.tts_hashes.json`。

### 常用命令

```bash
python tools/ia_audio.py sync --dry-run    # 只看会传什么
python tools/ia_audio.py status            # 本地 vs 远端
python tools/ia_audio.py url 2026-02-27-misunderstood-john-3-16
python tools/generate_tts.py --rebuild-missing   # 恢复本地预览缓存
python tools/generate_tts.py --force             # 全部重新生成
```

## 验证

```bash
curl -I "https://archive.org/download/reformnow-audio/2026-02-27-misunderstood-john-3-16_en.mp3"
```

正常情况下会返回 `302` 并跳转到某个 `ia*.us.archive.org` 节点，最终返回
`200`/`206`。`<audio>` 播放器不需要 CORS，可以直接使用。

如果页面里的播放器 404：

- 确认文件确实已上传（`python tools/ia_audio.py status`）；
- 确认 item 标识符与 `_config.yml` 的 `audio_base` 一致；
- archive.org 新 item 可能需要几分钟才会在 `download/` 路径生效。

## Git 历史清理

音频已经从当前版本和 Git 历史中移除（`git filter-repo --path assets/audio --invert-paths`），
因此 `.git` 体积显著下降。注意：

- 所有 commit hash 已改变，远程需要 `git push --force`；
- 其他人的旧克隆需要重新 clone，不能直接 pull；
- 本地 `assets/audio/` 仍保留一份未跟踪的音频缓存（在
  `../reformnow-audio-backup` 也有备份），用于后续增量上传/预览。

如果以后又误提交了音频，可以再次执行：

```bash
git filter-repo --path assets/audio --invert-paths --force
git push --force origin main
```
