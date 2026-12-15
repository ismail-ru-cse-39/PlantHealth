# Install stopped: no space left on device

`pip install -r requirements.txt` fails with:

```
OSError: [Errno 28] No space left on device
```

The Pi's disk filled up while pip was saving the download. The following "connection broken" line is that write failing. Torch is the package that needs the room: the download and the unpacked copy must both fit, so `/` needs about 3 GB free.

The failed attempt leaves a partial `.venv` and a pip cache. Remove those before trying again. From the `PlantHealth` directory:

```bash
df -h / /tmp
rm -rf .venv ~/.cache/pip
sudo apt clean
df -h /
```

The second `df` must show at least 3 GB available on `/`. Then install again:

```bash
python3 -m venv --system-site-packages .venv
.venv/bin/python -m pip install -r requirements.txt
```

If `/` is still under 3 GB free, the card cannot hold this environment. See which directories are using the space:

```bash
sudo du -xh --max-depth=1 / | sort -h
```
