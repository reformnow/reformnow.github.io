# 博客音频托管（Internet Archive）

GitHub Pages 不再存放 MP3。所有文章音频都放在 Internet Archive 的同一个 item 中：

- Item: <https://archive.org/details/reformnow-audio>
- 下载前缀: `https://archive.org/download/reformnow-audio/`
- 单篇英文/中文音频:
  - `https://archive.org/download/reformnow-audio/<slug>_en.mp3`
  - `https://archive.org/download/reformnow-audio/<slug>_zh.mp3`
- 希腊文示例音频: `https://archive.org/download/reformnow-audio/john_3_16_greek.mp3`

当前状态（2026-12）：

- 127 个 MP3，共 364.1 MB，公开可访问；
- 支持 HTTP Range（播放器可拖动进度条）；
- `python tools/ia_audio.py status` 显示本地与远端一致。

`_config.yml` 中的 `audio_base` 指向这个前缀，`_layouts/post.html` 会自动拼接文件名。
把 `audio_base` 留空即可回退到本地 `assets/audio/posts/`（仅适合离线开发）。

音频文件已被 `.gitignore` 和 Jekyll 的 `exclude` 排除：

- 不进入 Git 仓库；
- 不进入 GitHub Pages 发布产物；
- 本地文件只是生成/预览缓存。

## 选择生成与上传的位置（重要）

**推荐：本地生成 + 本地上传。** 原因是 edge-tts 在本地更稳定，而且可以先试听再上传。

**可选：GitHub Actions。** 适合经常直接在 GitHub 网页改文章、或从多台设备写作。
需要在仓库里配置 `IA_ACCESS_KEY_ID` 和 `IA_SECRET_ACCESS_KEY`。

> **不要混用两条路径。** 生成和上传必须在同一侧完成，否则
> `tools/.tts_hashes.json` 会让另一侧误以为音频已经是最新的：
>
> - 本地生成并提交了哈希，但没有本地上传 → CI 不会补传；
> - CI 生成并提交了哈希，但上传被跳过 → 本地 `sync` 也不会再传。
>
> 判断依据始终是 `tools/.tts_hashes.json` 与远端 item 的实际文件。

## 一次性配置（新机器）

1. 注册/登录 <https://archive.org/>。
2. 打开 <https://archive.org/account/s3.php> 生成 S3 keys。
3. 安装依赖：

   ```bash
   pip install -r tools/requirements-audio.txt
   # 如果缺少 ffmpeg:
   #   macOS: brew install ffmpeg
   #   Ubuntu: sudo apt-get install ffmpeg
   ```

4. 配置凭证（二选一）：

   **交互式**
   ```bash
   ia configure            # 输入 archive.org 邮箱和密码
   ```
   会写入 `~/.config/internetarchive/ia.ini`。

   **手动写 S3 keys**
   ```ini
   # ~/.config/internetarchive/ia.ini
   [general]
   screenname = kanglinyao

   [s3]
   access = YOUR_ACCESS_KEY
   secret = YOUR_SECRET_KEY
   ```
   然后 `chmod 600 ~/.config/internetarchive/ia.ini`。

5. 如果要用 GitHub Actions，再添加仓库 secrets：

   ```bash
   gh secret set IA_ACCESS_KEY_ID
   gh secret set IA_SECRET_ACCESS_KEY
   ```

   没配置 secrets 时，`audio.yml` 只发 warning 并跳过上传，不会把工作流跑红。

## 日常流程：本地（推荐）

1. 修改文章。
2. 生成变化的音频：
   ```bash
   python tools/generate_tts.py
   ```
   只重新生成内容哈希变化的文件；新文章也会自动生成。
3. 上传：
   ```bash
   python tools/ia_audio.py sync
   ```
   已存在且 MD5 一致的文件会跳过。
4. 核对：
   ```bash
   python tools/ia_audio.py status
   ```
5. 提交文章和更新后的 `tools/.tts_hashes.json`：
   ```bash
   git add _posts tools/.tts_hashes.json
   git commit -m "Add post ..."
   git push
   ```

## 日常流程：GitHub Actions

1. 配好上面两个 secrets。
2. 正常 push `_posts/**`。
3. `Sync audio to Internet Archive` 工作流会：
   - 按内容哈希生成变化的音频；
   - 上传到 archive.org；
   - 提交更新后的 `tools/.tts_hashes.json`。

手动全量重建（首次迁移、或本地没有音频缓存时）：

```bash
gh workflow run audio.yml -f force_generate=true
```

注意：CI checkout 里没有 MP3，`force_generate` 会重新合成全部 127 个文件，
耗时较长（runner 上限 330 分钟）。

## 常用命令

```bash
python tools/ia_audio.py sync --dry-run    # 只看会传什么
python tools/ia_audio.py sync --force-upload  # 忽略 MD5，重传所有文件
python tools/ia_audio.py status            # 本地 vs 远端
python tools/ia_audio.py url 2026-02-27-misunderstood-john-3-16
python tools/generate_tts.py --rebuild-missing   # 恢复本地预览缓存
python tools/generate_tts.py --force             # 全部重新生成
```

## 验证

```bash
# 跟随 302 跳转，最终应为 200
curl -sIL "https://archive.org/download/reformnow-audio/2026-02-27-misunderstood-john-3-16_en.mp3" \
  | grep -E "HTTP/|content-length|content-type"

# Range 请求应为 206
curl -sL -o /dev/null -D - -H "Range: bytes=0-1023" \
  "https://archive.org/download/reformnow-audio/2026-04-11-ask-seek-knock_en.mp3" \
  | grep -E "HTTP/|content-range"
```

`<audio>` 播放器不需要 CORS，可以直接使用这些直链。

## 故障排查

**播放器 404**

- `python tools/ia_audio.py status` 看文件是否在远端；
- 确认 item 标识符与 `_config.yml` 的 `audio_base` 一致；
- 刚上传的文件可能需要几十秒到几分钟才会被 metadata API 索引。
  刚执行完 `sync` 就查 `status` 可能显示“缺失”，等几分钟再查。

**401 / 403**

- 本机：`~/.config/internetarchive/ia.ini` 是否存在且权限为 `600`；
- CI：两个 secrets 是否都已添加。

**上传很慢或超时**

- 单个请求默认超时 300 秒，可用 `--timeout` 调整；
- `sync` 是逐文件上传，中断后重新执行会按 MD5 跳过已完成的文件。

**误把 MP3 提交进 Git**

```bash
git ls-files assets/audio        # 应该为空
```

如果非空，说明 `.gitignore` 没生效或文件是被强制添加的；先 `git rm -r --cached assets/audio`。

## Git 历史清理

音频已从当前版本和 Git 历史中移除：

```bash
git filter-repo --path assets/audio --invert-paths --force
```

结果：

- `.git` 从约 1.0 GB 降到约 115 MB；
- GitHub Pages 发布产物从约 505 MB 降到约 141 MB；
- 所有 commit hash 已改变，远程通过 force push 更新；
- 其他人的旧克隆需要重新 `git clone`，不能直接 pull；
- GitHub 后台的旧对象可能还需要一段时间才会被回收，仓库页面显示的 size
  不会立刻下降。

本地仍保留未跟踪的 `assets/audio/`，`../reformnow-audio-backup`
是迁移时的完整备份。确认 archive.org 上文件无误后，备份目录可以删除。

如果以后又误提交了音频：

```bash
git filter-repo --path assets/audio --invert-paths --force
git push --force origin main
```
