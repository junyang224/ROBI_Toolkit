#!/bin/bash
# Headless demo: fetch data subset, run the toolkit readers + eval_baselines.py on it,
# then compute the correct detection rate of the released baselines (docker/eval_cdr.py).
set -e
DATA=${DATA:-/data}
OBJECTS=${OBJECTS:-Zigzag}
T=/opt/ROBI_Toolkit
python3 $T/docker/fetch_robi.py --out "$DATA" --objects "$OBJECTS"
python3 $T/docker/run_readers.py --data "$DATA" --objects "$OBJECTS"
python3 $T/docker/eval_cdr.py --data "$DATA" --objects "$OBJECTS"
