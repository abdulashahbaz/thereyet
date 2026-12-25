"""A batch export: the same clip in six formats, one after the other."""
import subprocess
import sys

source, folder = sys.argv[1:]
jobs = [("small.mp4", ["-vf", "scale=640:-2", "-c:v", "libx264", "-preset", "medium"]),
        ("big.mp4", ["-c:v", "libx264", "-preset", "slow"]),
        ("web.webm", ["-vf", "scale=640:-2", "-c:v", "libvpx-vp9", "-b:v", "1M", "-row-mt", "1"]),
        ("hevc.mp4", ["-c:v", "libx265", "-preset", "fast", "-loglevel", "error"]),
        ("strip.gif", ["-vf", "fps=10,scale=320:-2"]),
        ("frames.jpg", ["-vf", "fps=1,scale=160:-2,tile=8x2", "-frames:v", "1"])]
for number, (name, options) in enumerate(jobs, 1):
    print("exporting %s (%d of %d)" % (name, number, len(jobs)), flush=True)
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", source] + options
                   + [folder + "/" + name], check=True)
print("done")
