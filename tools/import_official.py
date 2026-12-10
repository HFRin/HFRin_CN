#!/usr/bin/env python3
"""把 Twitter/X 官方数据导出（twitter-*.zip）导入 Incandescence 存档目录。

官方导出的 tweets.js 是 v1.1 结构，而阅读器/archive.py 的 build-index 期望：
  wayback_snapshots/html/<ts>_twitter_com_<user>_status_<id>.html   （clean-html 后的极简结构）
  wayback_snapshots/json/<同名>.json                                （v2 风格元数据）
  wayback_snapshots/image/<ts>_pbs.twimg.com_media_<basename>.<ext>
  wayback_snapshots/video/<ts>_video.twimg.com_amplify_video_<key>.mp4

本脚本只补齐缺失的推文，绝不覆盖已存在的 HTML/JSON（Wayback 真快照优先）。
幂等：重复运行不会产生新文件。

用法：
  python tools/import_official.py --zip D:/下载/twitter-xxx.zip \
      --snapshot-dir accounts/HFRin_CN/wayback_snapshots [--limit N] [--dry-run]
"""
from __future__ import annotations

import argparse
import html as html_mod
import json
import os
import re
import sys
import zipfile
from datetime import datetime, timezone

USERNAME = "HFRin_CN"
AUTHOR_ID = "1723532985679704064"

DEFAULT_CSS = """
body{margin:0;padding:20px;background:#000;min-height:100vh;box-sizing:border-box}
.tweet-container{font-family:Helvetica,Arial,sans-serif;padding:12px 16px;border:1px solid #cfd9de;border-radius:12px;margin:20px auto 0;background:#fff;display:flex;flex-direction:column;width:100%;max-width:600px}
.tweet-author{display:flex;align-items:center;gap:10px;margin-bottom:10px}
.tweet-author-profile-image img{width:48px;height:48px;border-radius:50%}
.tweet-author-name{font-weight:700}
.tweet-author-username{color:#536471}
.tweet-content{white-space:pre-wrap;word-break:break-word;font-size:17px;line-height:1.35}
.tweet-image{display:block;max-width:100%;border-radius:12px;margin:10px 0}
.embedded-tweet-container{border:1px solid #cfd9de;border-radius:12px;padding:10px;margin:10px 0}
.date{color:#536471;font-size:13px;margin:8px 0 0}
"""


def load_js_array(zf: zipfile.ZipFile, member: str):
    """读取 `window.YTD.xxx = [...]` 形式的数据文件。"""
    raw = zf.read(member).decode("utf-8-sig")
    start = raw.find("[")
    if start < 0:
        return []
    return json.loads(raw[start:])


def parse_created(s: str) -> datetime:
    """'Wed Dec 09 17:38:35 +0000 2026' -> aware datetime。"""
    return datetime.strptime(s, "%a %b %d %H:%M:%S %z %Y").astimezone(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def ts_prefix(dt: datetime) -> str:
    return dt.strftime("%Y%m%d%H%M%S")


def media_basename(url: str) -> str:
    m = re.search(r"/media/([^/?#]+?)\.(jpg|png|gif|webp|jpeg)", url or "", re.I)
    return m.group(1) if m else ""


_VIDEO_KEY_RE = re.compile(r"(?:amplify_video|ext_tw_video)[/_](\d+)|tweet_video[/_]([A-Za-z0-9_-]+)")


def video_key(url: str) -> str:
    m = _VIDEO_KEY_RE.search(url or "")
    if not m:
        return ""
    return m.group(1) or m.group(2) or ""


def pick_video_variant(info: dict) -> dict:
    """取码率最高的 mp4 变体。"""
    best = None
    for v in (info or {}).get("variants") or []:
        if v.get("content_type") != "video/mp4":
            continue
        if best is None or (v.get("bitrate") or 0) > (best.get("bitrate") or 0):
            best = v
    return best or {}


def fix_broken_image_refs(zf: zipfile.ZipFile, names: set, dirs: dict) -> int:
    """扫描已有 html 里的 ../image/ 引用，把缺失的文件按原文件名从官方包补回。

    官方包命名是 <tweet_id>-<basename>.<ext>，而快照引用名是
    <timestamp>_pbs.twimg.com_media_<basename>.<ext>，两者靠 basename 对上。
    """
    photo_map: dict[str, str] = {}
    for n in names:
        m = re.match(r"data/tweets_media/\d+-(.+)\.(jpg|jpeg|png|gif|webp)$", n, re.I)
        if m:
            photo_map.setdefault(m.group(1), n)

    fixed = 0
    for fname in os.listdir(dirs["html"]):
        if not fname.endswith(".html"):
            continue
        try:
            h = open(os.path.join(dirs["html"], fname), encoding="utf-8", errors="replace").read()
        except Exception:
            continue
        for ref in set(re.findall(r"\.\./image/([^\"'\s>]+)", h)):
            target = os.path.join(dirs["image"], ref)
            if os.path.exists(target):
                continue
            m = re.search(r"_media_(.+?)\.(jpg|jpeg|png|gif|webp)$", ref, re.I)
            if not m:
                continue
            src = photo_map.get(m.group(1))
            if not src:
                continue
            with zf.open(src) as fi, open(target, "wb") as fo:
                fo.write(fi.read())
            fixed += 1
    return fixed


def fix_missing_avatars(dirs: dict, timeout: int = 20) -> int:
    """补下载 html 里引用但本地缺失的历史头像（pid 从 json 的 users 反查 URL）。

    只补别人头像：Wayback 快照引用了 avatar_<pid>.jpg，但当时没抓下来。
    pbs.twimg.com 在部分网络下不可达，失败即跳过，不影响主流程。
    """
    import urllib.request

    needed: set[str] = set()
    for fname in os.listdir(dirs["html"]):
        if not fname.endswith(".html"):
            continue
        try:
            h = open(os.path.join(dirs["html"], fname), encoding="utf-8", errors="replace").read()
        except Exception:
            continue
        for pid in set(re.findall(r"\.\./avatar/avatar_(\d+)\.", h)):
            if not any(os.path.exists(os.path.join(dirs["avatar"], f"avatar_{pid}{e}"))
                       for e in (".jpg", ".png", ".jpeg", ".webp")):
                needed.add(pid)
    if not needed:
        return 0

    url_by_pid: dict[str, str] = {}
    for fname in os.listdir(dirs["json"]):
        if not fname.endswith(".json"):
            continue
        try:
            d = json.load(open(os.path.join(dirs["json"], fname), encoding="utf-8"))
        except Exception:
            continue
        for u in (d.get("includes") or {}).get("users") or []:
            pu = u.get("profile_image_url") or ""
            m = re.search(r"/profile_images/(\d+)/", pu)
            if m and m.group(1) not in url_by_pid:
                url_by_pid[m.group(1)] = pu

    saved = 0
    for pid in sorted(needed):
        url = url_by_pid.get(pid)
        if not url:
            continue
        ext = os.path.splitext(url.split("?")[0])[1] or ".jpg"
        out = os.path.join(dirs["avatar"], f"avatar_{pid}{ext}")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = r.read()
            if data:
                with open(out, "wb") as f:
                    f.write(data)
                saved += 1
        except Exception:
            continue
    return saved


def build_conversation_id(tweet: dict, by_id: dict) -> str:
    """官方导出没有 conversation_id，沿 in_reply_to 链回溯到根。"""
    cur = tweet
    seen = 0
    last_parent = tweet.get("in_reply_to_status_id_str") or ""
    while last_parent and seen < 64:
        parent = by_id.get(last_parent)
        if not parent:
            return last_parent  # 链断了：用最顶层的已知父 id 近似
        cur = parent
        seen += 1
        last_parent = cur.get("in_reply_to_status_id_str") or ""
    return cur.get("id_str") or tweet.get("id_str", "")


def render_html(tweet: dict, text: str, images: list[str], dt: datetime,
                css: str, name: str, username: str) -> str:
    body = html_mod.escape(text, quote=False).replace("\n", "<br>\n")
    img_tags = "\n".join(
        f'  <img class="tweet-image" src="{html_mod.escape(p, quote=True)}"/>' for p in images
    )
    return f"""<!-- Source: official Twitter archive -->
<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8"/>
<title>{html_mod.escape(name)}</title>
<style type="text/css">{css}</style>
</head>
<body>
<div class="tweet-container on">
<div id="nonjsonview">
  <div class="tweet-author">
  <div class="tweet-author-profile-image">
  <img alt="{html_mod.escape(name, quote=True)}" src="../avatar/avatar.jpg"/>
  </div>
  <div class="tweet-author-info">
  <div class="tweet-author-name">
  {html_mod.escape(name)}
  </div>
  <div class="tweet-author-username">
  @{html_mod.escape(username)}
  </div>
  </div>
  </div>
  <div class="tweet-content">
  {body}
{img_tags}
  <p class="date">
  <a href="/" id="parentdate">
  </a>
  </p>
  </div>
</div>
</div>
<script>
var dateString = "{iso(dt)}";
  var date = new Date(dateString);
  var currentURL = window.location.href;
  document.querySelector("#parentdate").innerText = date;
  document.querySelector("#parentdate").href = currentURL;
</script>
</body>
</html>
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--zip", required=True)
    ap.add_argument("--snapshot-dir", required=True)
    ap.add_argument("--limit", type=int, default=0, help="只处理前 N 条（调试用）")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-avatars", action="store_true", help="跳过历史头像补下载（离线环境）")
    args = ap.parse_args()

    snap = os.path.abspath(args.snapshot_dir)
    dirs = {k: os.path.join(snap, k) for k in ("html", "json", "image", "video", "avatar")}
    for d in dirs.values():
        os.makedirs(d, exist_ok=True)

    zf = zipfile.ZipFile(args.zip)
    names = set(zf.namelist())

    tweets = [t["tweet"] for t in load_js_array(zf, "data/tweets.js")]
    notes = {}
    if "data/note-tweet.js" in names:
        for item in load_js_array(zf, "data/note-tweet.js"):
            nt = item.get("noteTweet") or {}
            nid = str(nt.get("noteTweetId") or "")
            core = nt.get("core") or {}
            if nid and core.get("text"):
                notes[nid] = core["text"]

    prof_name, prof_user = "HFRin", USERNAME
    if "data/account.js" in names:
        acc = load_js_array(zf, "data/account.js")[0].get("account") or {}
        prof_name = acc.get("accountDisplayName") or prof_name
        prof_user = acc.get("username") or prof_user

    by_id = {t["id_str"]: t for t in tweets}

    existing_html = {f for f in os.listdir(dirs["html"]) if f.endswith(".html")}
    existing_ids = set()
    for f in existing_html:
        m = re.search(r"status_(\d+)\.html$", f)
        if m:
            existing_ids.add(m.group(1))

    # 先修已有快照的断图（按 html 里的原引用名精确落地）
    fixed_imgs = 0
    if not args.dry_run:
        fixed_imgs = fix_broken_image_refs(zf, names, dirs)
        if fixed_imgs:
            print(f"[import] 修复既有快照断图 {fixed_imgs} 张")
        if not args.no_avatars:
            got = fix_missing_avatars(dirs)
            if got:
                print(f"[import] 补下载历史头像 {got} 个")

    existing_img = set()
    for f in os.listdir(dirs["image"]):
        m = re.search(r"_media_(.+?)\.(jpg|png|gif|webp|jpeg)$", f, re.I)
        if m:
            existing_img.add(m.group(1))

    existing_vid = set()
    for f in os.listdir(dirs["video"]):
        k = video_key(f)
        if k:
            existing_vid.add(k)

    # 复用现成快照的 CSS，保证观感一致
    css = DEFAULT_CSS
    for f in sorted(existing_html)[:5]:
        try:
            h = open(os.path.join(dirs["html"], f), encoding="utf-8", errors="replace").read()
            m = re.search(r"<style[^>]*>(.*?)</style>", h, re.S)
            if m and len(m.group(1)) > 500:
                css = m.group(1)
                break
        except Exception:
            pass

    added_html = added_json = added_img = added_vid = skipped = 0
    media_missing = []

    targets = [t for t in tweets if t["id_str"] not in existing_ids]
    targets.sort(key=lambda t: t["id_str"])
    if args.limit:
        targets = targets[: args.limit]

    for t in targets:
        tid = t["id_str"]
        dt = parse_created(t["created_at"])
        ts = ts_prefix(dt)
        text = notes.get(tid) or t.get("full_text") or ""
        stem = f"{ts}_twitter_com_{USERNAME}_status_{tid}"

        # ---- 媒体 ----
        media_objs, media_keys, image_paths = [], [], []
        for m in (t.get("extended_entities") or {}).get("media") or []:
            mtype = m.get("type")
            if mtype == "photo":
                base = media_basename(m.get("media_url_https", ""))
                if not base:
                    continue
                mk = f"3_{m['id_str']}"
                media_keys.append(mk)
                media_objs.append({
                    "media_key": mk, "type": "photo",
                    "url": m.get("media_url_https", ""),
                    "width": m.get("sizes", {}).get("large", {}).get("w") or m.get("original_info", {}).get("width"),
                    "height": m.get("sizes", {}).get("large", {}).get("h") or m.get("original_info", {}).get("height"),
                })
                src = None
                for ext in ("jpg", "jpeg", "png", "gif", "webp"):
                    cand = f"data/tweets_media/{tid}-{base}.{ext}"
                    if cand in names:
                        src = cand
                        break
                ext = os.path.splitext(src)[1].lstrip(".") if src else "jpg"
                out_name = f"{ts}_pbs.twimg.com_media_{base}.{ext}"
                out_path = os.path.join(dirs["image"], out_name)
                image_paths.append(f"../image/{out_name}")
                if base not in existing_img:
                    if src and not args.dry_run:
                        with zf.open(src) as fi, open(out_path, "wb") as fo:
                            fo.write(fi.read())
                        existing_img.add(base)
                        added_img += 1
                    elif not src:
                        media_missing.append(f"{tid}-{base}")
            elif mtype in ("video", "animated_gif"):
                info = m.get("video_info") or {}
                best = pick_video_variant(info)
                key = video_key(best.get("url", ""))
                if not key:
                    continue
                mk = f"{'7' if mtype == 'video' else '16'}_{m['id_str']}"
                media_keys.append(mk)
                media_objs.append({
                    "media_key": mk, "type": mtype,
                    "preview_image_url": m.get("media_url_https", ""),
                    "variants": info.get("variants") or [],
                })
                src = f"data/tweets_media/{tid}-{key}.mp4"
                if src not in names:
                    cands = [n for n in names if n.startswith(f"data/tweets_media/{tid}-") and n.endswith(".mp4")]
                    src = cands[0] if cands else None
                if key not in existing_vid:
                    if src and not args.dry_run:
                        out_name = f"{ts}_video.twimg.com_amplify_video_{key}.mp4" if mtype == "video" \
                            else f"{ts}_video.twimg.com_tweet_video_{key}.mp4"
                        with zf.open(src) as fi, open(os.path.join(dirs["video"], out_name), "wb") as fo:
                            fo.write(fi.read())
                        existing_vid.add(key)
                        added_vid += 1
                    elif not src:
                        media_missing.append(f"{tid}-{key}")

        # ---- json（v2 风格）----
        refs = []
        if t.get("in_reply_to_status_id_str"):
            refs.append({"type": "replied_to", "id": t["in_reply_to_status_id_str"]})
        if t.get("quoted_status_id_str"):
            refs.append({"type": "quoted", "id": t["quoted_status_id_str"]})

        data = {
            "id": tid,
            "text": text,
            "created_at": iso(dt),
            "conversation_id": build_conversation_id(t, by_id),
            "author_id": AUTHOR_ID,
            "lang": t.get("lang") or "",
            "edit_history_tweet_ids": [tid],
            "possibly_sensitive": bool(t.get("possibly_sensitive")),
            "public_metrics": {
                "like_count": int(t.get("favorite_count") or 0),
                "retweet_count": int(t.get("retweet_count") or 0),
            },
            "entities": {"urls": (t.get("entities") or {}).get("urls") or []},
        }
        if refs:
            data["referenced_tweets"] = refs
        if media_keys:
            data["attachments"] = {"media_keys": media_keys}
        if t.get("in_reply_to_screen_name"):
            data["in_reply_to_screen_name"] = t["in_reply_to_screen_name"]

        payload = {
            "data": data,
            "includes": {
                "media": media_objs,
                "users": [{
                    "id": AUTHOR_ID,
                    "name": prof_name,
                    "username": prof_user,
                    "profile_image_url": "",
                }],
            },
        }

        if not args.dry_run:
            with open(os.path.join(dirs["json"], stem + ".json"), "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False)
            added_json += 1

            with open(os.path.join(dirs["html"], stem + ".html"), "w", encoding="utf-8", newline="\n") as f:
                f.write(render_html(t, text, image_paths, dt, css, prof_name, prof_user))
            added_html += 1
        else:
            added_json += 1
            added_html += 1

    print(f"[import] 官方推文 {len(tweets)} 条，已存在 {len(existing_ids)} 条，本次处理 {len(targets)} 条")
    print(f"[import] 新增 html {added_html} / json {added_json} / 图片 {added_img} / 视频 {added_vid}")
    if media_missing:
        print(f"[import] 缺失媒体文件 {len(media_missing)} 个（前 5：{media_missing[:5]}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
