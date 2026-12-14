# ROBI_Toolkit (IROS 2021, "ROBI: A Multi-View Dataset for Reflective Objects in Robotic Bin-Picking")
# CPU-only image: Python toolkit + released baseline results scorer.
#
# Build:
#   docker build -t osrr/junyang224__robi_toolkit:demo .
# Run the demo (downloads ~180 MB of baseline results + a ~70 MB subset of the
# Zigzag scenes via HTTP range reads of the public Google Drive zips, runs the
# toolkit readers and eval_baselines.py, then scores PPF/Line2D/AAE and compares
# the correct detection rates with Fig. 9 of the paper):
#   docker run --rm --cpus=3 --name osrr_robi -v <data>:/data osrr/junyang224__robi_toolkit:demo
# Other objects / all objects (each object adds ~70 MB and ~25 min of range reads):
#   docker run --rm --cpus=3 -e OBJECTS=Zigzag,Gear -v <data>:/data osrr/junyang224__robi_toolkit:demo
#   docker run --rm --cpus=3 -e OBJECTS=all        -v <data>:/data osrr/junyang224__robi_toolkit:demo
#
# RAL 2021 ("Probabilistic Multi-View Fusion of Active Stereo Depth Maps for Robotic
# Bin-Picking"): photometric depth confidence + multi-view depth fusion vs GT depth on
# 8 Ensenso views of Zigzag and Chrome_screw Scene 5 (~170 MB of range reads, ~5 min):
#   docker run --rm --cpus=3 --name osrr_robi -v <data>:/data osrr/junyang224__robi_toolkit:demo \
#       bash docker/run_fusion_demo.sh
#
# The image runs as the non-root user "robi" (uid 1000): <data> must be writable by it,
# or pass -u $(id -u):$(id -g).
FROM python:3.8-slim

# ruamel.yaml >= 0.18 removed yaml.load(..., Loader=yaml.CLoader) used by inout.py -> pin 0.17
RUN pip install --no-cache-dir "numpy<1.25" "opencv-python-headless<4.9" "ruamel.yaml==0.17.21" \
        "ruamel.yaml.clib<0.2.9" "scipy<1.11"

COPY . /opt/ROBI_Toolkit
WORKDIR /opt/ROBI_Toolkit
ENV ROBI_TOOLKIT=/opt/ROBI_Toolkit OBJECTS=Zigzag PYTHONUNBUFFERED=1
RUN useradd --create-home --uid 1000 robi
USER robi
CMD ["bash", "/opt/ROBI_Toolkit/docker/run_demo.sh"]
