"""Extract GOES-19 cloud motion from two pre-noon public cloud masks per day."""

import io
import math
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256

import numpy as np

from .common import RAW, write

sys.path.insert(0, str(RAW / "lib"))
import h5py

HOST = "https://noaa-goes19.s3.amazonaws.com/"


def download(url):
    return subprocess.check_output(
        ["curl", "-fsSL", "--retry", "3", "--retry-delay", "1", "--max-time", "30", url]
    )


def stamp(s):
    return datetime.fromisoformat(s).timestamp()


def crop(key):
    path = RAW / (key.split("/")[-1] + ".npz")
    if path.exists():
        with np.load(path) as z:
            return z["mask"], str(z["digest"])
    raw = download(HOST + key)
    with h5py.File(io.BytesIO(raw)) as f:
        proj = f["goes_imager_projection"].attrs

        def attr(name):
            return np.asarray(proj[name]).item()

        a, b = attr("semi_major_axis"), attr("semi_minor_axis")
        h = a + attr("perspective_point_height")
        lat = math.radians(40.7789)
        lon = math.radians(-73.9692 - attr("longitude_of_projection_origin"))
        geoc = math.atan((b / a) ** 2 * math.tan(lat))
        radius = b / math.sqrt(1 - (1 - (b / a) ** 2) * math.cos(geoc) ** 2)
        sx = h - radius * math.cos(geoc) * math.cos(lon)
        sy = -radius * math.cos(geoc) * math.sin(lon)
        sz = radius * math.sin(geoc)
        angles = [
            math.atan2(sz, sx),
            math.asin(-sy / math.sqrt(sx * sx + sy * sy + sz * sz)),
        ]
        indices = []
        for axis, angle in zip(("y", "x"), angles):
            ds = f[axis]
            coords = ds[:] * ds.attrs["scale_factor"] + ds.attrs["add_offset"]
            ix = int(np.argmin(abs(coords - angle)))
            assert abs(float(coords[ix]) - angle) < 0.000029
            indices.append(ix)
        y, x = indices
        mask = f["BCM"][y - 65 : y + 66, x - 65 : x + 66]
    digest = sha256(raw).hexdigest()
    np.savez_compressed(path, mask=mask, digest=digest)
    return mask, digest


def day_clouds(day):
    day = date.fromisoformat(day)
    prefix = f"ABI-L2-ACMC/{day:%Y/%j}/15/"
    listing = ET.fromstring(download(HOST + "?list-type=2&prefix=" + prefix))
    objects = [
        (stamp(o.findtext("{*}LastModified")), o.findtext("{*}Key"))
        for o in listing.findall("{*}Contents")
    ]
    masks = []
    sources = []
    for minute in (30, 50):
        gate = datetime(
            day.year, day.month, day.day, 15, minute, tzinfo=UTC
        ).timestamp()
        choices = [(t, k) for t, k in objects if 0 <= gate - t <= 600]
        if not choices:
            return {"day": str(day), "missing": "no timely S3 publication"}
        t, k = max(choices)
        mask, digest = crop(k)
        masks.append(mask)
        sources.append({"key": k, "published": t, "sha256": digest})
    old, new = masks
    ref = new[35:96, 35:96]
    fits = []
    for dy in range(-12, 13):
        for dx in range(-12, 13):
            before = old[35 - dy : 96 - dy, 35 - dx : 96 - dx]
            valid = (before <= 1) & (ref <= 1)
            if valid.mean() >= 0.95:
                fits.append(
                    ((before[valid] != ref[valid]).mean(), dx * dx + dy * dy, dy, dx)
                )
    if not fits:
        return {"day": str(day), "missing": "insufficient classified pixels"}
    err, _, dy, dx = min(fits)
    # Scan starts, rather than file receipt times, determine displacement per minute.
    scans = [
        datetime.strptime(re.search(r"_s(\d{13})", s["key"])[1], "%Y%j%H%M%S")
        .replace(tzinfo=UTC)
        .timestamp()
        for s in sources
    ]
    noon = gate + 600
    paths = []
    for t in np.linspace(noon, noon + 3600, 13):
        periods = (t - scans[1]) / (scans[1] - scans[0])
        y = 65 - round(dy * periods)
        x = 65 - round(dx * periods)
        tile = new[y - 2 : y + 3, x - 2 : x + 3]
        if tile.shape != (5, 5) or np.mean(tile <= 1) < 0.8:
            return {"day": str(day), "missing": "incomplete extrapolation"}
        paths.append(float(tile[tile <= 1].mean()))
    return {
        "day": str(day),
        "cloud": float(np.mean(paths)),
        "dx": dx,
        "dy": dy,
        "disagreement": float(err),
        "sources": sources,
    }


if __name__ == "__main__":
    days = [str(date(2026, 9, 1) + timedelta(days=i)) for i in range(61)]
    with ThreadPoolExecutor(4) as pool:
        rows = list(pool.map(day_clouds, days))
    write("weather-satellite.json", rows)
    print("Complete days:", sum("cloud" in r for r in rows), "of", len(rows))
