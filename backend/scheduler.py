"""별도 프로세스로 실행하는 시연용 전체 셀러 검증 작업자."""
import argparse
import logging
import time
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=False)

from backend import service


def main():
    parser = argparse.ArgumentParser(description="전체 셀러의 프로모션 검증")
    parser.add_argument("--interval", type=int, default=3600, help="검증 종료 후 다음 실행까지의 초 (기본 3600)")
    parser.add_argument("--once", action="store_true", help="한 번만 검증하고 종료")
    args = parser.parse_args()
    if args.interval < 1:
        parser.error("--interval은 1초 이상이어야 합니다")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    service.seed()
    while True:
        try:
            run = service.validate_all()
            logging.info("검증 실행 %s: %s (%s개 셀러)", run["id"], run["status"], len(run["results"]))
            if args.once:
                return 0 if run["status"] == "완료" else 1
        except Exception:
            logging.exception("전체 검증 실행 실패")
            if args.once:
                return 1
        time.sleep(args.interval)


if __name__ == "__main__":
    raise SystemExit(main())
