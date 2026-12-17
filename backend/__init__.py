from pathlib import Path

from dotenv import load_dotenv

# 명시적으로 설정된 시스템 환경변수를 우선한다.
load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=False)
