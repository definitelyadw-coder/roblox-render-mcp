"""ffmpeg stage: join clips with transitions, mix sound, burn subtitles."""
import json, os, shutil, subprocess, sys, tempfile

TRANSITIONS = {"fade", "fadeblack", "fadewhite", "dissolve", "wipeleft", "wiperight", "slideleft",
               "slideright", "circleopen", "circleclose", "pixelize", "zoomin"}


def ff(*args):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *args], check=True)


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", path],
                         check=True, capture_output=True, text=True).stdout
    d = json.loads(out)
    video = next(s for s in d["streams"] if s["codec_type"] == "video")
    return (float(d["format"]["duration"]), video["width"], video["height"],
            any(s["codec_type"] == "audio" for s in d["streams"]))


def join(paths, out, transition="fade", length=0.5):
    info = [probe(p) for p in paths]
    w, h = info[0][1], info[0][2]
    length = max(0.04, min(length, min(i[0] for i in info) / 3))
    if transition == "cut":
        length = 0.04
    transition = transition if transition in TRANSITIONS else "fade"
    args, graph = [], []
    for p in paths:
        args += ["-i", p]
    for i, (dur, _, _, sound) in enumerate(info):
        graph.append(f"[{i}:v]scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,"
                     f"setsar=1,fps=24,format=yuv420p,settb=AVTB[v{i}]")
        src = f"[{i}:a]" if sound else f"anullsrc=r=44100:cl=stereo,atrim=duration={dur},"
        graph.append(f"{src}aresample=44100,aformat=channel_layouts=stereo,apad,atrim=duration={dur}[a{i}]")
    v, a, total = "v0", "a0", info[0][0]
    for i in range(1, len(paths)):
        graph.append(f"[{v}][v{i}]xfade=transition={transition}:duration={length}:offset={total - length}[x{i}]")
        graph.append(f"[{a}][a{i}]acrossfade=d={length}[y{i}]")
        v, a, total = f"x{i}", f"y{i}", total + info[i][0] - length
    ff(*args, "-filter_complex", ";".join(graph), "-map", f"[{v}]", "-map", f"[{a}]",
       "-c:v", "libx264", "-crf", "20", "-c:a", "aac", out)


def mix(video, tracks, out):
    dur, _, _, sound = probe(video)
    args, graph, labels = ["-i", video], [], ["[0:a]"] if sound else []
    for i, t in enumerate(tracks, 1):
        path = os.path.join("audio", os.path.basename(t["file"]))
        if t.get("loop"):
            args += ["-stream_loop", "-1"]
        args += ["-i", path]
        start = max(0, float(t.get("start", 0)))
        end = min(dur, float(t.get("end", dur)))
        chain = [f"atrim=duration={max(0.1, end - start)}", "aresample=44100", "aformat=channel_layouts=stereo",
                 f"volume={float(t.get('volume', 1))}"]
        if t.get("fade_in"):
            chain.append(f"afade=t=in:d={float(t['fade_in'])}")
        if t.get("fade_out"):
            real = end - start if t.get("loop") else min(end - start, probe_audio(path))
            chain.append(f"afade=t=out:st={max(0, real - float(t['fade_out']))}:d={float(t['fade_out'])}")
        chain.append(f"adelay={int(start * 1000)}:all=1")
        graph.append(f"[{i}:a]{','.join(chain)}[s{i}]")
        labels.append(f"[s{i}]")
    graph.append(f"{''.join(labels)}amix=inputs={len(labels)}:duration=longest:normalize=0,"
                 f"alimiter,apad,atrim=duration={dur}[mix]")
    ff(*args, "-filter_complex", ";".join(graph), "-map", "0:v", "-map", "[mix]",
       "-c:v", "copy", "-c:a", "aac", out)


def probe_audio(path):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                                check=True, capture_output=True, text=True).stdout)


def stamp(t):
    cs = int(round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02}:{cs // 100 % 60:02}.{cs % 100:02}"


def subtitles(video, subs, style, out):
    _, w, h, _ = probe(video)
    size = int(h * float(style.get("size", 0.06)))
    r, g, b = style.get("color", [255, 255, 255])
    colour = f"&H00{b:02X}{g:02X}{r:02X}"
    box = style.get("box", True)
    align, margin = {"top": (8, 0.07), "middle": (5, 0), "bottom": (2, 0.08)}[style.get("position", "bottom")]
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}", "WrapStyle: 0", "",
        "[V4+ Styles]",
        "Format: Name,Fontname,Fontsize,PrimaryColour,OutlineColour,BackColour,Bold,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV",
        f"Style: s,DejaVu Sans,{size},{colour},{'&H60000000' if box else '&H00000000'},&H60000000,-1,"
        f"{3 if box else 1},{max(2, size // 8)},0,{align},{w // 14},{w // 14},{int(h * margin)}",
        "", "[Events]", "Format: Layer,Start,End,Style,Text"]
    for s in subs:
        text = str(s["text"]).replace("{", "(").replace("}", ")").replace("\\", "/").replace("\n", "\\N")
        lines.append(f"Dialogue: 0,{stamp(s['start'])},{stamp(s['end'])},s,{text}")
    d = tempfile.mkdtemp()
    ass = os.path.join(d, "subs.ass")
    with open(ass, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    ff("-i", video, "-vf", f"ass={ass}", "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "copy", out)


def finish(video, cfg, out):
    d = tempfile.mkdtemp()
    if cfg.get("subtitles"):
        step = os.path.join(d, "sub.mp4")
        subtitles(video, cfg["subtitles"], cfg.get("subtitle_style", {}), step)
        video = step
    if cfg.get("audio"):
        step = os.path.join(d, "audio.mp4")
        mix(video, cfg["audio"], step)
        video = step
    shutil.move(video, out)


def montage(cfg, out):
    paths = [os.path.join("clips", f"{i}.mp4") for i, _ in enumerate(cfg["clips"])]
    d = tempfile.mkdtemp()
    joined = os.path.join(d, "joined.mp4")
    join(paths, joined, cfg.get("transition", "fade"), float(cfg.get("transition_duration", 0.5)))
    finish(joined, cfg, out)
