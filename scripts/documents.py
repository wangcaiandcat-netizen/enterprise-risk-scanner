"""Optional offline PDF reading aid. Print physical pages without saving a second ledger."""
import argparse
from importlib import import_module
from pathlib import Path
import re
import shutil
import subprocess
import sys


def check_pdf(path):
    with path.open("rb") as stream:
        if not stream.read(1024).lstrip().startswith(b"%PDF-"):
            raise ValueError(f"{path.name} 未识别为 PDF，请确认是否返回空文件或验证页面")


def pdf_pages(path):
    errors = []
    for module in ("pdftotext", "pymupdf", "fitz", "pypdf", "pdfplumber"):
        try:
            if module == "pdftotext":
                binary = shutil.which(module)
                if not binary:
                    continue
                proc = subprocess.run([binary, "-layout", "-enc", "UTF-8", str(path.resolve()), "-"],
                                      capture_output=True, check=True, timeout=150)
                pages = proc.stdout.decode().removesuffix("\f").split("\f")
            else:
                lib = import_module(module)
                if module == "pypdf":
                    pages = [(p.extract_text() or "") for p in lib.PdfReader(str(path)).pages]
                else:
                    with lib.open(str(path)) as doc:
                        pages = ([(p.extract_text() or "") for p in doc.pages] if module == "pdfplumber"
                                 else [p.get_text() for p in doc])
            if pages:
                return module, pages
        except ImportError:
            continue
        except Exception as exc:
            errors.append(module + "/" + type(exc).__name__)
    raise ValueError("需用宿主查看 PDF 或 OCR，未找到可用文字解析结果 " + " ".join(errors))


def main():
    parser = argparse.ArgumentParser(description="离线查看 PDF。可跟多个检索词，命中任意一个即列出整页。")
    parser.add_argument("pdf", type=Path)
    parser.add_argument("terms", nargs="*")
    args = parser.parse_args()
    try:
        check_pdf(args.pdf)
        engine, pages = pdf_pages(args.pdf)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    terms = [re.sub(r"\s+", "", t).casefold() for t in args.terms]
    weak, matched = [], []
    for i, page in enumerate(pages, 1):
        compact = re.sub(r"\s+", "", page).casefold()
        if len(compact) < 40 or "\ufffd" in compact or "(cid:" in compact:
            weak.append(i)
        if not terms or any(term in compact for term in terms):
            matched.append(i)
    print(f"{engine} 共 {len(pages)} 页，列出 {matched}，需查看原图的低文字量或异常页 {weak}", file=sys.stderr)
    for i in matched:
        print(f"\n=== 第 {i} 页 ===\n{pages[i - 1]}")


if __name__ == "__main__":
    main()
