import argparse
import json
import os
import sys
import time
import tempfile


def setup_env():
    if "RESOLVE_SCRIPT_API" not in os.environ:
        os.environ["RESOLVE_SCRIPT_API"] = r"C:\ProgramData\Blackmagic Design\DaVinci Resolve\Support\Developer\Scripting"
    if "RESOLVE_SCRIPT_LIB" not in os.environ:
        os.environ["RESOLVE_SCRIPT_LIB"] = r"C:\Program Files\Blackmagic Design\DaVinci Resolve\fusionscript.dll"
    api = os.environ["RESOLVE_SCRIPT_API"]
    modules = os.path.join(api, "Modules")
    if modules not in sys.path:
        sys.path.insert(0, modules)


def fail(msg, code=2):
    print(json.dumps({"status": "error", "message": msg}, ensure_ascii=False))
    sys.stderr.write(msg + "\n")
    sys.exit(code)


def main():
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass
    parser = argparse.ArgumentParser()
    parser.add_argument("psd")
    parser.add_argument("--timeline", default=None)
    parser.add_argument("--item-index", type=int, default=None)
    parser.add_argument("--status-file", default=None)
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--lua", default=os.path.join(os.environ.get("APPDATA", ""), "Blackmagic Design", "DaVinci Resolve", "Support", "Fusion", "Scripts", "Comp", "PSD2Fusion.lua"))
    args = parser.parse_args()
    args.lua = os.path.abspath(args.lua)

    setup_env()

    psd = os.path.abspath(args.psd)
    if not os.path.isfile(psd):
        fail("PSD file not found: " + psd, 2)

    try:
        import DaVinciResolveScript as dvr
    except Exception as e:
        fail("Could not import DaVinciResolveScript: " + str(e), 2)

    resolve = dvr.scriptapp("Resolve")
    if resolve is None:
        fail("Could not connect to DaVinci Resolve (scriptapp returned None).", 2)

    pm = resolve.GetProjectManager()
    project = pm.GetCurrentProject()
    if project is None:
        fail("No current project.", 2)

    timeline = None
    if args.timeline:
        # find by name in current project
        count = project.GetTimelineCount()
        for i in range(1, count + 1):
            t = project.GetTimelineByIndex(i)
            if t is not None and t.GetName() == args.timeline:
                timeline = t
                break
        if timeline is None:
            fail("Timeline not found: " + args.timeline, 2)
    else:
        timeline = project.GetCurrentTimeline()
        if timeline is None:
            fail("No current timeline.", 2)

    # find fusion comp item
    items = []
    track_count = timeline.GetTrackCount("video")
    for ti in range(1, track_count + 1):
        n = timeline.GetItemListInTrack("video", ti)
        if n:
            for it in n:
                items.append((ti, it))

    candidates = []
    for ti, it in items:
        try:
            comp = it.GetFusionCompByIndex(1)
        except Exception:
            comp = None
        if comp is not None:
            candidates.append((ti, it, comp))

    if not candidates:
        fail("No FusionComp item found.", 2)

    if args.item_index is not None:
        idx = args.item_index - 1
        if idx < 0 or idx >= len(candidates):
            fail("item-index out of range.", 2)
        ti, item, comp = candidates[idx]
    else:
        ti, item, comp = candidates[0]

    # Ensure target timeline/item active on Fusion page
    fusion_page_opened = False
    timecode_used = None
    try:
        if project.GetCurrentTimeline() is None or project.GetCurrentTimeline().GetName() != timeline.GetName():
            project.SetCurrentTimeline(timeline)
    except Exception:
        pass
    # move playhead
    try:
        start_tc = timeline.GetStartTimecode()
        start_frame = timeline.GetStartFrame()
        item_start = item.GetStart()
        fr = None
        try:
            fr = float(timeline.GetSettings().get("timelineFrameRate")) if isinstance(timeline.GetSettings(), dict) else None
        except Exception:
            fr = None
        if fr is None:
            try:
                fr = float(project.GetSetting("timelineFrameRate"))
            except Exception:
                fr = None
        if start_frame and item_start is not None and fr and start_tc:
            offset_frames = int(item_start - start_frame)
            fps_i = int(round(float(fr)))
            parts = [int(p) for p in start_tc.split(":")]
            if len(parts) == 4 and fps_i > 0:
                h, m, sec, frm = parts
                total = ((h * 3600 + m * 60 + sec) * fps_i) + frm + offset_frames
                total = max(0, total)
                h = total // (3600 * fps_i)
                rem = total % (3600 * fps_i)
                m = rem // (60 * fps_i)
                rem %= (60 * fps_i)
                sec = rem // fps_i
                frm = rem % fps_i
                tc = "%02d:%02d:%02d:%02d" % (h, m, sec, frm)
            else:
                tc = start_tc
            timecode_used = tc
            timeline.SetCurrentTimecode(tc)
        else:
            timecode_used = start_tc
            timeline.SetCurrentTimecode(start_tc)
    except Exception:
        try:
            tc = timeline.GetStartTimecode()
            timecode_used = tc
            timeline.SetCurrentTimecode(tc)
        except Exception:
            pass

    opened = resolve.OpenPage("fusion")
    if not opened:
        fail("Could not open Fusion page.", 2)
    fusion_page_opened = True

    fusion = resolve.Fusion()
    if fusion is None:
        fail("Fusion() returned None.", 2)
    active = fusion.GetCurrentComp()
    if active is None:
        fail("No active Fusion comp.", 2)

    # identity check via token
    import uuid
    token = str(uuid.uuid4())
    item_comp = item.GetFusionCompByIndex(1)
    item_comp.SetData("PSD2Fusion.TargetToken", token)
    active_token = None
    try:
        active_token = active.GetData("PSD2Fusion.TargetToken")
    except Exception:
        active_token = None
    # clear token on both
    try:
        item_comp.SetData("PSD2Fusion.TargetToken", "")
    except Exception:
        pass
    try:
        active.SetData("PSD2Fusion.TargetToken", "")
    except Exception:
        pass
    if active_token != token:
        fail("対象アイテムのFusionCompがFusionページでアクティブになっていません", 2)

    comp = active

    status_file = args.status_file
    if not status_file:
        fd, status_file = tempfile.mkstemp(prefix="psd2fusion_", suffix=".json")
        os.close(fd)
        os.remove(status_file)
    status_file = os.path.abspath(status_file)

    # clear status file
    try:
        if os.path.exists(status_file):
            os.remove(status_file)
    except Exception:
        pass

    comp.SetData("PSD2Fusion.AutomationSource", psd)
    comp.SetData("PSD2Fusion.AutomationStatusFile", status_file)

    try:
        comp.ExecuteFile(args.lua, {})
    except Exception as e:
        try:
            comp.SetData("PSD2Fusion.AutomationSource", "")
            comp.SetData("PSD2Fusion.AutomationStatusFile", "")
        except Exception:
            pass
        fail("ExecuteFile failed: " + str(e), 2)

    # poll
    deadline = time.time() + args.timeout
    result = None
    while time.time() < deadline:
        if os.path.exists(status_file):
            try:
                with open(status_file, "r", encoding="utf-8") as f:
                    result = json.load(f)
                break
            except Exception:
                pass
        time.sleep(0.25)

    # cleanup data keys (best effort)
    try:
        comp.SetData("PSD2Fusion.AutomationSource", "")
        comp.SetData("PSD2Fusion.AutomationStatusFile", "")
    except Exception:
        pass

    if result is None:
        fail("Timed out waiting for status file.", 1)

    result["project"] = project.GetName()
    result["timeline"] = timeline.GetName()
    result["item"] = item.GetName() if hasattr(item, "GetName") else str(item)
    result["comp_index"] = 1
    result["lua"] = args.lua
    result["fusion_page_opened"] = fusion_page_opened
    result["timecode"] = timecode_used

    print(json.dumps(result, ensure_ascii=False))
    if result.get("status") == "ok":
        sys.exit(0)
    else:
        sys.stderr.write(str(result.get("message", "")) + "\n")
        sys.exit(1)


if __name__ == "__main__":
    main()
