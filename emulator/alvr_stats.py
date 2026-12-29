"""ALVR's own account of the video delay, stage by stage:  python -m emulator.alvr_stats [SECONDS]"""
import asyncio
import json
import sys
import time

import numpy as np
import websockets

STAGES = [("game_time_s", "game"), ("server_compositor_s", "SteamVR"), ("encoder_s", "encoding"), ("network_s", "network"),
          ("decoder_s", "decoding"), ("decoder_queue_s", "waiting after decoding"), ("client_compositor_s", "Quest drawing"),
          ("vsync_queue_s", "waiting for the display"), ("total_pipeline_latency_s", "TOTAL")]


async def collect(seconds):
    rows, summary = [], None
    name = "additional_headers" if int(websockets.__version__.split(".")[0]) >= 14 else "extra_headers"
    async with websockets.connect("ws://127.0.0.1:8082/api/events", max_size=None, **{name: {"X-ALVR": "true"}}) as ws:
        end = time.time() + seconds
        while time.time() < end:
            try:
                e = json.loads(await asyncio.wait_for(ws.recv(), max(0.05, end - time.time())))
            except asyncio.TimeoutError:
                break
            kind = e.get("event_type", e)
            if kind.get("id") == "GraphStatistics":
                rows.append(kind["data"])
            elif kind.get("id") == "StatisticsSummary":
                summary = kind["data"]
    return rows, summary


def main():
    rows, summary = asyncio.run(collect(float(sys.argv[1]) if len(sys.argv) > 1 else 8))
    if not rows:
        sys.exit("no numbers: is it streaming?")
    print(f"{len(rows)} frames; ms, typical and 95 %")
    for key, name in STAGES:
        v = 1000 * np.array([r[key] for r in rows])
        print(f"  {name:<24}{np.median(v):7.1f}{np.percentile(v, 95):7.1f}")
    print(f"  fps {np.median([r['client_fps'] for r in rows]):.0f} on the Quest, {np.median([r['server_fps'] for r in rows]):.0f} on the PC; "
          f"{np.median([r['bitrate_bps'] for r in rows]) / 1e6:.0f} Mbit/s; packets lost: {summary['packets_lost_total'] if summary else '?'}")


if __name__ == "__main__":
    main()
