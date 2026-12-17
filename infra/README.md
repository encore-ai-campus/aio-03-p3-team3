# NSP AWS CDK 골격

EC2의 VPC, 퍼블릭 서브넷, 암호화된 루트 디스크, 보안 그룹과 Systems Manager 접속 역할을 정의하는 Python CDK 프로젝트입니다. 기본값에서는 인바운드 포트가 닫혀 있습니다. 퍼블릭 IP는 EC2가 Systems Manager에 접속하기 위한 아웃바운드 통신에 사용됩니다.

새 인스턴스가 처음 부팅할 때 앱 코드와 Python 의존성을 설치하고 API와 대시보드를 systemd 서비스로 실행하도록 준비합니다. 두 서비스는 인스턴스 내부 주소에만 바인딩됩니다. AWS 인증이 가능한 사용자는 Systems Manager 포트 포워딩을 통해 대시보드에 접속할 수 있습니다. 소스 파일은 배포할 때 필요한 Python 코드와 requirements.txt만 압축하며 `.env`, 데이터베이스, 자격 증명은 포함하지 않습니다.

CDK의 첫 부팅 서비스와 운영 Compose는 별도로 배포됩니다. 공개 접속에는 로그인과 HTTPS를 제공하는 GitHub Actions의 운영 Compose 배포를 사용합니다. 인스턴스에 저장된 데이터는 교체나 삭제 전에 백업하세요. EC2, EBS, 퍼블릭 IPv4에는 AWS 요금이 발생할 수 있습니다.

## Duck DNS로 운영 웹 공개

1. Duck DNS에서 이 프로젝트의 서브도메인을 등록합니다.
2. 프로덕션 EC2의 기존 스택에서 `EnablePublicWebAccess=true`를 지정합니다. 변경 세트에서 기존 인스턴스가 유지되는지 검토한 뒤 적용합니다. 스택은 Caddy에 TCP 80·443을 열고 `PublicWebIpv4`에 고정 IPv4를 출력합니다.
3. Duck DNS의 IPv4를 `PublicWebIpv4`로 지정합니다. EC2의 `/opt/nsp/.env`에 스킴 없이 `NSP_DOMAIN=<이름>.duckdns.org`를 입력합니다.
4. `main`에서 GitHub Actions의 `NSP CI and delivery` 워크플로를 실행합니다. Caddy가 공개 인증서를 발급받으면 외부에서 `https://<이름>.duckdns.org`와 `/health`, `/_stcore/health`를 확인합니다.

## 로컬에서 템플릿 확인

프로젝트 루트에서 PowerShell을 실행합니다. Python, Node.js와 패키지 설치를 위한 네트워크가 필요합니다.

```powershell
python -m venv infra/.venv
infra/.venv/Scripts/python.exe -m pip install -r infra/requirements.txt
infra/.venv/Scripts/python.exe -m unittest discover -s infra/tests -v
cd infra
# 현재 터미널에서 CDK가 사용할 Python 환경 활성화
. ./.venv/Scripts/Activate.ps1
npx aws-cdk@2.1151.0 synth
```

`synth`는 템플릿을 생성하는 로컬 작업이며 AWS에 인프라를 만들지 않습니다. CDK CLI를 처음 실행하면 npm 패키지를 내려받을 수 있습니다. 실제 배포에는 AWS 계정·리전 설정, 해당 환경의 CDK bootstrap 및 적절한 권한이 필요합니다. 배포 전 `cdk diff`로 리소스와 비용을 검토하세요.

접속은 AWS Systems Manager Session Manager를 전제로 합니다. 인스턴스의 네트워크에서 Systems Manager 엔드포인트에 접근할 수 있어야 하고, 접속하는 사용자에게도 별도 권한이 필요합니다.
