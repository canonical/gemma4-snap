"""Run against the selected 12B OVMS on a qualification device."""

import argparse
import base64
import json
import struct
import urllib.request
import zlib


MODEL = "gemma4-12b-ov"


def red_square():
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data)))

    header = struct.pack(">2I5B", 64, 64, 8, 2, 0, 0, 0)
    pixels = (b"\x00" + b"\xff\x00\x00" * 64) * 64
    image = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
             + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b""))
    return "data:image/png;base64," + base64.b64encode(image).decode()


def check(url):
    with urllib.request.urlopen(f"{url}/models", timeout=15) as response:
        if MODEL not in {m["id"] for m in json.load(response)["data"]}:
            raise RuntimeError(f"{MODEL} is not served by {url}")
    for label, content, expected in [
        ("text", "What is two plus two? Answer with the number only.", ("4", "four")),
        ("vision", [{"type": "image_url", "image_url": {"url": red_square()}},
                    {"type": "text", "text": "Name the color of this square."}], ("red",)),
    ]:
        body = dict(model=MODEL, temperature=0, max_tokens=128,
                    messages=[dict(role="user", content=content)])
        request = urllib.request.Request(f"{url}/chat/completions", json.dumps(body).encode(),
                                         {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=300) as response:
            result = json.load(response)
        answer = result["choices"][0]["message"]["content"]
        if result["model"] != MODEL or not answer or not any(word in answer.lower() for word in expected):
            raise RuntimeError(f"{label}: unexpected inference response: {result}")
        print(f"{MODEL} {label}: {answer.strip()}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8336/v3")
    check(parser.parse_args().url.rstrip("/"))
