#!/bin/bash
# RAL 2021 demo ("Probabilistic Multi-View Fusion of Active Stereo Depth Maps for
# Robotic Bin-Picking"): fetch 8 Ensenso views (depth, pattern stereo pair, GT depth,
# camera poses) of one GT-depth scene per object through HTTP range reads of the public
# ROBI zips (~50 MB per object), then run docker/eval_fusion.py.
set -e
DATA=${DATA:-/data}
FUSION_OBJECTS=${FUSION_OBJECTS:-Zigzag,Chrome_screw}
SCENE=${SCENE:-5}
VIEWS=${VIEWS:-8}
T=${ROBI_TOOLKIT:-/opt/ROBI_Toolkit}
for obj in ${FUSION_OBJECTS//,/ }; do
    python3 "$T/docker/fetch_robi_subset.py" --object "$obj" --scene "$SCENE" --views "$VIEWS" --out "$DATA/ROBI"
done
python3 "$T/docker/eval_fusion.py" --data "$DATA/ROBI" --objects "$FUSION_OBJECTS" --scene "$SCENE"
