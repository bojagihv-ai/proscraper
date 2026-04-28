"""
main.py
───────
크롤러 진입점.

실행 예시:
  # URL을 인수로 직접 전달
  python main.py https://example.com https://example.com/page2

  # URL 파일에서 읽기 (한 줄에 하나씩)
  python main.py --file urls.txt

  # 출력 파일 이름 지정
  python main.py --file urls.txt --output my_results

  # robots.txt 무시 (자신이 운영하는 서버 등 허가된 경우에만)
  python main.py --file urls.txt --no-robots
"""

import argparse
import logging
import sys
from pathlib import Path

from config import OUTPUT_FORMAT
from crawler import Crawler
from proxy_manager import ProxyManager
from session_manager import SessionManager

# ─── 로깅 설정 ──────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("scraper.log", encoding="utf-8"),
    ],
)
logger = logging.getLogger(__name__)


# ─── CLI 파서 ────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Anti-bot 우회 웹 크롤러",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "urls", nargs="*", help="크롤링할 URL (공백으로 구분)"
    )
    parser.add_argument(
        "--file", "-f", type=Path,
        help="URL 목록 파일 (한 줄에 URL 하나, # 주석 허용)",
    )
    parser.add_argument(
        "--output", "-o", default="results",
        help=f"출력 파일 이름 (확장자 제외, 기본: results.{OUTPUT_FORMAT})",
    )
    parser.add_argument(
        "--no-robots", action="store_true",
        help="robots.txt 확인 건너뜀 (허가된 서버에만 사용)",
    )
    parser.add_argument(
        "--proxies", nargs="+", metavar="PROXY",
        help="프록시 목록 직접 지정 (설정 파일보다 우선)",
    )
    return parser.parse_args()


# ─── URL 로더 ────────────────────────────────────────────

def load_urls(args: argparse.Namespace) -> list[str]:
    """CLI 인수 및 파일에서 URL을 수집하고 중복을 제거한다."""
    urls = list(args.urls)

    if args.file:
        if not args.file.exists():
            logger.error("URL 파일이 없습니다: %s", args.file)
            sys.exit(1)
        with open(args.file, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    urls.append(line)

    # 순서 유지하면서 중복 제거
    seen: set[str] = set()
    unique: list[str] = []
    for u in urls:
        if u not in seen:
            seen.add(u)
            unique.append(u)

    return unique


# ─── 진입점 ──────────────────────────────────────────────

def main() -> None:
    args = parse_args()
    urls = load_urls(args)

    if not urls:
        logger.error("크롤링할 URL이 없습니다. --help 참조")
        sys.exit(1)

    logger.info("=== 크롤러 시작 | 총 %d개 URL ===", len(urls))

    # 커맨드라인에서 프록시를 직접 지정한 경우 우선 적용
    proxy_manager = ProxyManager(proxy_list=args.proxies) if args.proxies else ProxyManager()

    crawler = Crawler(
        proxy_manager=proxy_manager,
        session_manager=SessionManager(),
        respect_robots=not args.no_robots,
    )

    results = crawler.crawl_urls(urls)
    output_path = crawler.save_results(results, filename=args.output)

    # 요약 출력
    ok = sum(1 for r in results if r.status == "ok")
    failed = sum(1 for r in results if r.status == "failed")
    skipped = sum(1 for r in results if r.status == "skipped")

    logger.info("=== 완료 | 성공=%d, 실패=%d, 건너뜀=%d ===", ok, failed, skipped)
    logger.info("결과 파일: %s", output_path)


if __name__ == "__main__":
    main()
