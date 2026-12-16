from __future__ import annotations

import argparse
import sys

from .config import project_home
from .data_layout import ensure_layout

USAGE = """
Plant health on the Raspberry Pi. You only run these commands.

Final test. The camera and the moisture sensor are read for you:
  ./run.sh live

Collect training data from the sensors. The class is the only thing you type:
  ./run.sh collect --leaf Healthy --moisture Adequate
  ./run.sh collect --leaf Damaged --moisture Dry
  ./run.sh collect --leaf Wilting --moisture Wet
  ./run.sh collect --leaf Yellowing

Leaf folders: data/leaf/Damaged  data/leaf/Healthy  data/leaf/Wilting  data/leaf/Yellowing
Moisture file: data/moisture/readings.csv
Columns include units and quality metadata:
id,timestamp,image,moisture_raw,moisture_pct,air_temp_c,air_humidity_pct,
leaf_label,moisture_label,device_id,session_id,source,quality_flags,
moisture_raw_unit,moisture_pct_unit,air_temp_unit,air_humidity_unit

Add more photographs or rows in that same layout, then:
  ./run.sh train
  ./run.sh test

Train and test pick up whatever is in the data folder. The code stays as it is.

Two-node runtime:
  ./run.sh sense
  ./run.sh decide

""".strip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="plant_health", description="Plant health from a leaf image and soil moisture.")
    sub = parser.add_subparsers(dest="command")

    live = sub.add_parser("live", help="Read the camera and moisture sensor and print Healthy or Not healthy.")
    live.add_argument("--once", action="store_true", help="Print one decision and stop.")

    collect = sub.add_parser("collect", help="Store one camera frame, one moisture reading, or both.")
    collect.add_argument("--leaf", default="", help="Damaged, Healthy, Wilting, or Yellowing.")
    collect.add_argument("--moisture", default="", help="Dry, Adequate, or Wet.")

    train = sub.add_parser("train", help="Train from data/ and save the models.")
    train.add_argument("--epochs", type=int, default=6)

    sub.add_parser("test", help="Score the held-out photographs and moisture readings.")
    dashboard = sub.add_parser("dashboard", help="Serve the local Flask dashboard.")
    dashboard.add_argument("--host", default="127.0.0.1")
    dashboard.add_argument("--port", type=int, default=5000)

    sense = sub.add_parser("sense", help="Run the sensor MQTT publisher.")
    decide = sub.add_parser("decide", help="Run the MQTT decision service and dashboard.")
    decide.add_argument("--dashboard-host", default="127.0.0.1")
    decide.add_argument("--dashboard-port", type=int, default=5000)

    args = parser.parse_args(argv)
    if not args.command:
        print(USAGE)
        return 0
    home = project_home()
    ensure_layout(home)
    try:
        if args.command == "live":
            from .live import run_live
            run_live(home, once=args.once)
        elif args.command == "collect":
            from .collect import collect_sample
            saved = collect_sample(home, leaf_label=args.leaf or None, moisture_label=args.moisture or None)
            print(f"Saved {saved['id']}")
            if saved["image"]:
                print(f"Image {saved['image']}")
            if saved["moisture_label"]:
                percent = saved["moisture_pct"]
                shown = "not calibrated yet" if percent is None else f"{percent:.0f}%"
                print(f"Moisture {saved['moisture_label']} {shown}")
        elif args.command == "train":
            from .commands import train_project
            train_project(home, epochs=args.epochs)
        elif args.command == "test":
            from .commands import test_project
            test_project(home)
        elif args.command == "dashboard":
            from .dashboard import create_app
            create_app(home).run(host=args.host, port=args.port)
        elif args.command == "sense":
            from .mqtt_nodes import run_sense_node
            run_sense_node(home)
        elif args.command == "decide":
            from .mqtt_nodes import run_decide_node
            run_decide_node(home, args.dashboard_host, args.dashboard_port)
    except (RuntimeError, ValueError, FileNotFoundError) as exc:
        print(exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
