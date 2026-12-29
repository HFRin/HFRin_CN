#!/usr/bin/env python3
"""补抓 Wayback 还没存档的最新推文（数据来自 FxEmbed / api.fxtwitter.com）。

用途：当 Wayback Machine 没有新快照时，让「增量更新」仍能拿到账号的新推文。
它只新增缺失的 JSON（v2 风格，与 archive.py 的 build-index / render-html 兼容），
不覆盖任何已有文件；随后由工作流里的 render-html / fetch-image / fetch-video /
clean-html / build-index 完成 HTML 渲染、媒体下载与索引构建。

用法（在 accounts/<USERNAME>/ 目录下）：
  python3 ../../tools/sync_fxtwitter.py --user HFRin_CN --snap-dir ./wayback_snapshots
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

# 默认走服务器上的只读中转（GitHub Actions 出口 IP 会被 FxEmbed 直接返回 404）；
# 可通过环境变量 FX_API_BASE 覆盖，直连 api.fxtwitter.com 作为最后兜底。
DEFAULT_API_BASES = ["https://hrt.hfserver.top/fx-relay", "https://api.fxtwitter.com"]
FX_CDN_BASE = os.environ.get("FX_CDN_BASE", "https://hrt.hfserver.top/fx-relay/fx-cdn").rstrip("/")
UA = "HFRinTracker-ArchiveSync/1.0 (+https://twitter.hfrin.com/)"


def log(msg: str) -> None:
    print("[fx-sync] " + msg, flush=True)


def strip_q(url) -> str:
    return (url or "").split("?", 1)[0]


def to_iso(s: str) -> str:
    dt = datetime.strptime(s, "%a %b %d %H:%M:%S %z %Y").astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def to_ts(s: str) -> str:
    dt = datetime.strptime(s, "%a %b %d %H:%M:%S %z %Y").astimezone(timezone.utc)
    return dt.strftime("%Y%m%d%H%M%S")


def http_json(url: str, timeout: int = 30) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def api_bases() -> list[str]:
    env = os.environ.get("FX_API_BASE", "").strip()
    bases = [env] if env else list(DEFAULT_API_BASES)
    for b in DEFAULT_API_BASES:
        if b not in bases:
            bases.append(b)
    return [b.rstrip("/") for b in bases if b]


def statuses_url(base: str, user: str, query: list[tuple[str, str]]) -> str:
    return base + "/2/profile/" + urllib.parse.quote(user) + "/statuses?" + urllib.parse.urlencode(query)


def fetch_page(user: str, cursor: str | None = None, retries: int = 4):
    variants = [[("with_replies", "1"), ("limit", "20")], [("limit", "20")]]
    last = ""
    for attempt in range(retries):
        for base in api_bases():
            for params in variants:
                q = list(params)
                if cursor:
                    q.append(("cursor", cursor))
                url = statuses_url(base, user, q)
                try:
                    data = http_json(url)
                    if isinstance(data, dict) and data.get("code") == 200 and isinstance(data.get("results"), list) and data.get("results"):
                        return data
                    last = "%s -> code=%r" % (base, data.get("code") if isinstance(data, dict) else type(data).__name__)
                except urllib.error.HTTPError as e:
                    last = "%s -> HTTP %s" % (base, e.code)
                except Exception as e:  # noqa: BLE001
                    last = "%s -> %s: %s" % (base, type(e).__name__, e)
        time.sleep(2 + attempt * 2)
    log("page fetch failed after %d tries: %s" % (retries, last))
    return None


def map_user(a: dict) -> dict:
    return {
        "id": str(a.get("id") or ""),
        "name": a.get("name") or "",
        "username": a.get("screen_name") or a.get("username") or "",
        "profile_image_url": strip_q(a.get("avatar_url") or a.get("profile_image_url") or ""),
    }


def add_media(st: dict, ctx: dict) -> list[str]:
    media = st.get("media") or {}
    items = media.get("all") if isinstance(media, dict) else []
    keys: list[str] = []
    for m in items or []:
        if not isinstance(m, dict):
            continue
        mtype = (m.get("type") or "").lower()
        mid = str(m.get("id") or "")
        if not mid:
            continue
        if mtype == "photo":
            mk = "3_" + mid
            obj = {
                "media_key": mk,
                "type": "photo",
                "url": strip_q(m.get("url")),
                "width": m.get("width"),
                "height": m.get("height"),
            }
        elif mtype in ("video", "animated_gif", "gif"):
            mk = ("16_" if mtype in ("animated_gif", "gif") else "7_") + mid
            variants = []
            seen = set()
            for f in m.get("formats") or []:
                u = (f or {}).get("url") or ""
                if not u:
                    continue
                if (f.get("container") == "mp4") or (".mp4" in u):
                    if u in seen:
                        continue
                    seen.add(u)
                    v = {"content_type": "video/mp4", "url": u}
                    if f.get("bitrate") is not None:
                        v["bitrate"] = f.get("bitrate")
                        v["bit_rate"] = f.get("bitrate")
                    variants.append(v)
            if not variants and m.get("url"):
                variants.append({"content_type": "video/mp4", "url": m.get("url")})
            obj = {
                "media_key": mk,
                "type": "animated_gif" if mtype in ("animated_gif", "gif") else "video",
                "preview_image_url": strip_q(m.get("thumbnail_url")),
                "variants": variants,
            }
        else:
            continue
        ctx["media"].setdefault(mk, obj)
        keys.append(mk)
    return keys


def map_status(st: dict, ctx: dict, depth: int = 0) -> dict:
    sid = str(st.get("id") or "")
    author = st.get("author") or {}
    aid = str(author.get("id") or "")
    if aid:
        ctx["users"].setdefault(aid, map_user(author))
    media_keys = add_media(st, ctx)
    data = {
        "id": sid,
        "text": st.get("text") if st.get("text") is not None else (st.get("raw_text") or ""),
        "created_at": to_iso(st.get("created_at") or ""),
        "conversation_id": str(st.get("conversation_id") or sid),
        "author_id": aid,
        "lang": st.get("lang") or "",
        "edit_history_tweet_ids": [sid],
        "possibly_sensitive": bool(st.get("possibly_sensitive")),
        "public_metrics": {
            "like_count": int(st.get("likes") or 0),
            "retweet_count": int(st.get("reposts") or 0),
            "reply_count": int(st.get("replies") or 0),
            "quote_count": int(st.get("quotes") or 0),
        },
        "entities": {},
    }
    refs = []
    replying = st.get("replying_to")
    if replying:
        rid = str(replying.get("id") or "") if isinstance(replying, dict) else str(replying)
        if rid:
            refs.append({"type": "replied_to", "id": rid})
            if isinstance(replying, dict):
                rc = replying.get("conversation_id")
                if rc:
                    data["conversation_id"] = str(rc)
                if depth < 2 and replying.get("author") and replying.get("created_at"):
                    try:
                        ctx["tweets"].setdefault(rid, map_status(replying, ctx, depth + 1))
                    except Exception:
                        pass
    quote = st.get("quote")
    if isinstance(quote, dict) and quote.get("id"):
        qid = str(quote.get("id"))
        refs.append({"type": "quoted", "id": qid})
        if quote.get("type") == "status" and depth < 2 and quote.get("author"):
            try:
                ctx["tweets"].setdefault(qid, map_status(quote, ctx, depth + 1))
            except Exception:
                pass
    if refs:
        data["referenced_tweets"] = refs
    if media_keys:
        data["attachments"] = {"media_keys": media_keys}
    return data


def video_urls(st: dict):
    media = st.get("media") or {}
    items = media.get("all") if isinstance(media, dict) else []
    for m in items or []:
        if not isinstance(m, dict):
            continue
        mtype = (m.get("type") or "").lower()
        if mtype not in ("video", "animated_gif", "gif"):
            continue
        best_url, best_br = "", -1
        for f in m.get("formats") or []:
            u = (f or {}).get("url") or ""
            if not u:
                continue
            if (f.get("container") == "mp4") or (".mp4" in u):
                br = f.get("bitrate") or f.get("bit_rate") or 0
                if br >= best_br:
                    best_br, best_url = br, u
        if not best_url:
            best_url = m.get("url") or ""
        if best_url:
            yield best_url


def video_filename(ts: str, url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    base = re.sub(r"[^\w\-_.]", "_", (parsed.netloc + parsed.path).strip("/"))[:120]
    if not base.lower().endswith(".mp4"):
        base += ".mp4"
    return ts + "_" + base


def ensure_videos(st: dict, snap_dir: str, dry_run: bool = False) -> int:
    """下载该推文的视频到 video/（命名与 archive.py fetch-video 一致）。"""
    video_dir = os.path.join(snap_dir, "video")
    os.makedirs(video_dir, exist_ok=True)
    try:
        ts = to_ts(st.get("created_at") or "")
    except Exception:
        return 0
    done = 0
    for url in video_urls(st):
        fname = video_filename(ts, url)
        fpath = os.path.join(video_dir, fname)
        if os.path.exists(fpath) and os.path.getsize(fpath) > 0:
            continue
        if dry_run:
            log("DRY video %s" % fname)
            done += 1
            continue
        parsed = urllib.parse.urlparse(url)
        proxy = FX_CDN_BASE + "/" + parsed.netloc + (parsed.path or "") + ("?" + parsed.query if parsed.query else "")
        part = fpath + ".part"
        try:
            req = urllib.request.Request(proxy, headers={"User-Agent": UA, "Accept": "*/*"})
            with urllib.request.urlopen(req, timeout=120) as r, open(part, "wb") as f:
                while True:
                    chunk = r.read(262144)
                    if not chunk:
                        break
                    f.write(chunk)
            if os.path.getsize(part) < 1024:
                raise RuntimeError("downloaded file too small")
            os.replace(part, fpath)
            log("video saved %s (%d KB)" % (fname, os.path.getsize(fpath) // 1024))
            done += 1
        except Exception as e:  # noqa: BLE001
            try:
                if os.path.exists(part):
                    os.remove(part)
            except OSError:
                pass
            log("video download failed %s: %s" % (fname, e))
    return done


def collect(user: str, snap_dir: str, max_pages: int):
    html_dir = os.path.join(snap_dir, "html")
    json_dir = os.path.join(snap_dir, "json")
    known = set()
    for d in (html_dir, json_dir):
        if os.path.isdir(d):
            for fn in os.listdir(d):
                m = re.search(r"status_(\d+)\.(?:html|json)$", fn)
                if m:
                    known.add(m.group(1))

    new: dict[str, dict] = {}
    recent: dict[str, dict] = {}
    cursor = None
    seen_cursors = set()
    wanted = user.lower()
    for _page in range(max_pages):
        data = fetch_page(user, cursor)
        if not data:
            break
        results = data.get("results") or []
        hit_known = False
        for st in results:
            if not isinstance(st, dict):
                continue
            sid = str(st.get("id") or "")
            if not sid:
                continue
            author = (st.get("author") or {}).get("screen_name") or ""
            if author.lower() != wanted:
                continue
            recent.setdefault(sid, st)
            if sid in known:
                hit_known = True
                continue
            if sid not in new:
                new[sid] = st
        bottom = (data.get("cursor") or {}).get("bottom")
        if not bottom or bottom in seen_cursors or hit_known:
            break
        seen_cursors.add(bottom)
        cursor = bottom
    return known, list(new.values()), list(recent.values())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--user", default="HFRin_CN")
    ap.add_argument("--snap-dir", default="./wayback_snapshots")
    ap.add_argument("--pages", type=int, default=6, help="最多翻几页（每页 ~16-28 条）")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    snap = os.path.abspath(args.snap_dir)
    json_dir = os.path.join(snap, "json")
    html_dir = os.path.join(snap, "html")
    os.makedirs(json_dir, exist_ok=True)
    os.makedirs(html_dir, exist_ok=True)

    known, statuses, recent = collect(args.user, snap, max(1, args.pages))
    statuses.sort(key=lambda s: (str(s.get("created_at") or ""), int(s.get("id") or 0)))
    added = 0
    for st in statuses:
        try:
            ts = to_ts(st.get("created_at") or "")
        except Exception as e:  # noqa: BLE001
            log("skip %s: bad created_at (%s)" % (st.get("id"), e))
            continue
        sid = str(st.get("id") or "")
        stem = "%s_twitter_com_%s_status_%s" % (ts, args.user, sid)
        jpath = os.path.join(json_dir, stem + ".json")
        hpath = os.path.join(html_dir, stem + ".html")
        if os.path.exists(jpath) or os.path.exists(hpath):
            continue
        ctx = {"users": {}, "media": {}, "tweets": {}}
        try:
            data = map_status(st, ctx)
        except Exception as e:  # noqa: BLE001
            log("skip %s: map failed (%s)" % (sid, e))
            continue
        ctx["tweets"].pop(sid, None)
        payload = {
            "data": data,
            "includes": {
                "media": list(ctx["media"].values()),
                "users": list(ctx["users"].values()),
                "tweets": list(ctx["tweets"].values()),
            },
        }
        if args.dry_run:
            log("DRY %s" % stem)
        else:
            with open(jpath, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False)
        added += 1
    videos = 0
    for st in recent:
        videos += ensure_videos(st, snap, args.dry_run)
    log("existing %d, fetched new %d, written %d, videos %d" % (len(known), len(statuses), added, videos))
    return 0


if __name__ == "__main__":
    sys.exit(main())
