"""Opt-in download of a pinned Windows CPU runner and one local model. No API key."""
import hashlib
import platform
import shutil
from pathlib import Path
from zipfile import ZipFile

import requests


ROOT = Path(__file__).resolve().parent / "runtime"
BUILD = "b13435"
BUNDLE = f"llama-{BUILD}-bin-win-cpu-x64.zip"
WEIGHTS = "Qwen3-4B-Instruct-2507-Q4_K_M.gguf"
REVISION = "a06e946bb6b655725eafa393f4a9745d460374c9"
FILES = [
    (BUNDLE, f"https://github.com/ggml-org/llama.cpp/releases/download/{BUILD}/{BUNDLE}",
     27614131, "370cb8d2d0c1735a5fb83eec6d4a6916f39566b9fbb864baee9f0d409b47189c"),
    (WEIGHTS, f"https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/resolve/{REVISION}/{WEIGHTS}",
     2497281120, "3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597"),
]


def verified(path, size, digest):
    if not path.is_file() or path.stat().st_size != size:
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == digest


def download(name, url, size, digest):
    final = ROOT / name
    if final.exists():
        if not verified(final, size, digest):
            raise SystemExit(f"已有文件校验失败，请检查 {name}。")
        print(f"已校验 {name}", flush=True)
        return final
    part = ROOT / (name + ".part")
    offset = part.stat().st_size if part.exists() else 0
    if offset and offset >= size and not verified(part, size, digest):
        offset = 0
    if shutil.disk_usage(ROOT).free < size - offset + 300_000_000:
        raise SystemExit("项目所在磁盘可用空间不足。")
    if offset < size:
        headers = {"Range": f"bytes={offset}-"} if offset else {}
        print(f"下载 {name}，从 {offset // 1000000} MB 开始", flush=True)
        try:
            with requests.get(url, stream=True, headers=headers, timeout=(20, 120)) as response:
                if response.status_code == 206:
                    if not response.headers.get("Content-Range", "").startswith(f"bytes {offset}-"):
                        raise SystemExit("下载续传位置异常，已停止。")
                elif response.status_code == 200:
                    offset = 0
                else:
                    raise SystemExit(f"下载未完成，HTTP {response.status_code}。")
                with part.open("ab" if offset else "wb") as stream:
                    for chunk in response.iter_content(2**20):
                        if stream.tell() + len(chunk) > size:
                            raise SystemExit("下载大小超过预期，已停止。")
                        stream.write(chunk)
                        if stream.tell() // 250_000_000 > offset // 250_000_000:
                            offset = stream.tell()
                            print(f"{offset // 1000000} MB / {size // 1000000} MB", flush=True)
        except requests.RequestException as exc:
            raise SystemExit(f"下载中断（{type(exc).__name__}），重新运行可续传。") from None
    if not verified(part, size, digest):
        raise SystemExit(f"{name} 未通过大小或 SHA-256 校验，已停止。")
    part.rename(final)
    print(f"SHA-256 通过 · {name}", flush=True)
    return final


def main():
    if platform.system() != "Windows" or platform.machine().lower() not in ("amd64", "x86_64"):
        raise SystemExit("本安装脚本适用于 Windows x64。")
    ROOT.mkdir(exist_ok=True)
    archive = download(*FILES[0])
    destination = ROOT / BUILD
    destination.mkdir(exist_ok=True)
    with ZipFile(archive) as bundle:
        for member in bundle.infolist():
            name = Path(member.filename).name
            if name == "llama-server.exe" or name.lower().endswith(".dll"):
                output = destination / name
                if output.is_file():
                    with bundle.open(member) as source:
                        digest = hashlib.file_digest(source, "sha256").hexdigest()
                    if verified(output, member.file_size, digest):
                        continue
                with bundle.open(member) as source, output.open("wb") as target:
                    shutil.copyfileobj(source, target)
    if not (destination / "llama-server.exe").is_file():
        raise SystemExit("压缩包中未找到本地推理服务。")
    download(*FILES[1])
    print("安装完成。运行 .\\start_local.ps1 启动模型。")


if __name__ == "__main__":
    main()
