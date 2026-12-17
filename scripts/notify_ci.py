"""GitHub Actions 실패를 메일 API에 전달한다. 인증정보는 출력하지 않는다."""
import os
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from backend.notifications import send

run_url = f'{os.getenv("GITHUB_SERVER_URL", "https://github.com")}/{os.getenv("GITHUB_REPOSITORY", "")}/actions/runs/{os.getenv("GITHUB_RUN_ID", "")}'
failure_stage = f'테스트 {os.getenv("TEST_OUTCOME", "unknown")}, 이미지 빌드 {os.getenv("BUILD_OUTCOME", "unknown")}, 커밋 {os.getenv("GITHUB_SHA", "")}'
result = send("CI", failure_stage, run_url)
print("CI 알림 상태:", result["status"])
if result["status"] != "API 접수":
    sys.exit(1)
