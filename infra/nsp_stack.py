"""Private-by-default EC2 foundation for the NSP demo application."""
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from aws_cdk import CfnCondition, CfnOutput, CfnParameter, Fn, Stack
from aws_cdk import aws_ec2 as ec2
from aws_cdk import aws_iam as iam
from aws_cdk import aws_s3_assets as assets
from constructs import Construct


def package_application():
    """Package only application files: never upload .env, data, or credentials."""
    root = Path(__file__).resolve().parents[1]
    build_dir = root / "infra" / ".build"
    build_dir.mkdir(exist_ok=True)
    archive = build_dir / "application.zip"
    files = [root / "requirements.txt"]
    for directory in ("backend", "frontend"):
        files.extend(sorted((root / directory).glob("*.py")))
    with ZipFile(archive, "w", compression=ZIP_DEFLATED) as output:
        for path in files:
            entry = ZipInfo(path.relative_to(root).as_posix(), (2020, 1, 1, 0, 0, 0))
            entry.compress_type = ZIP_DEFLATED
            output.writestr(entry, path.read_bytes())
    return archive


class NspStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        vpc = ec2.Vpc(
            self, "Vpc", max_azs=2, nat_gateways=0,
            subnet_configuration=[ec2.SubnetConfiguration(
                name="Public", subnet_type=ec2.SubnetType.PUBLIC, cidr_mask=24,
            )],
        )
        security_group = ec2.SecurityGroup(
            self, "InstanceSecurityGroup", vpc=vpc,
            description="NSP demo host: no inbound access by default",
            allow_all_outbound=True,
        )
        role = iam.Role(
            self, "InstanceRole", assumed_by=iam.ServicePrincipal("ec2.amazonaws.com"),
            managed_policies=[iam.ManagedPolicy.from_aws_managed_policy_name(
                "AmazonSSMManagedInstanceCore")],
        )
        app_asset = assets.Asset(self, "Application", path=str(package_application()))
        app_asset.grant_read(role)
        host = ec2.Instance(
            self, "Host", vpc=vpc,
            vpc_subnets=ec2.SubnetSelection(subnet_type=ec2.SubnetType.PUBLIC),
            instance_type=ec2.InstanceType("t3.small"),
            machine_image=ec2.MachineImage.latest_amazon_linux2023(),
            security_group=security_group, role=role,
            require_imdsv2=True,
            block_devices=[ec2.BlockDevice(
                device_name="/dev/xvda",
                volume=ec2.BlockDeviceVolume.ebs(
                    20, encrypted=True, volume_type=ec2.EbsDeviceVolumeType.GP3,
                    delete_on_termination=True,
                ),
            )],
        )
        host.user_data.add_commands(
            "set -euxo pipefail",
            "dnf install -y python3.12 python3.12-pip unzip",
            "id nsp >/dev/null 2>&1 || useradd --system --home-dir /opt/nsp nsp",
            "mkdir -p /opt/nsp /var/lib/nsp",
            f"aws s3 cp '{app_asset.s3_object_url}' /tmp/nsp-application.zip",
            "unzip -o /tmp/nsp-application.zip -d /opt/nsp",
            "python3.12 -m venv /opt/nsp/.venv",
            "/opt/nsp/.venv/bin/pip install -r /opt/nsp/requirements.txt",
            "chown -R nsp:nsp /opt/nsp /var/lib/nsp",
            "cat > /etc/systemd/system/nsp-api.service <<'EOF'\n"
            "[Unit]\nDescription=NSP API\nAfter=network-online.target\nWants=network-online.target\n"
            "[Service]\nUser=nsp\nWorkingDirectory=/opt/nsp\nEnvironment=NSP_DB_PATH=/var/lib/nsp/nsp.db\n"
            "ExecStart=/opt/nsp/.venv/bin/uvicorn backend.main:app --host 127.0.0.1 --port 8000\n"
            "Restart=on-failure\n[Install]\nWantedBy=multi-user.target\nEOF",
            "cat > /etc/systemd/system/nsp-dashboard.service <<'EOF'\n"
            "[Unit]\nDescription=NSP dashboard\nAfter=nsp-api.service\nRequires=nsp-api.service\n"
            "[Service]\nUser=nsp\nWorkingDirectory=/opt/nsp\n"
            "ExecStart=/opt/nsp/.venv/bin/streamlit run frontend/app.py --server.address 127.0.0.1 --server.port 8501 --server.headless true\n"
            "Restart=on-failure\n[Install]\nWantedBy=multi-user.target\nEOF",
            "systemctl daemon-reload",
            "systemctl enable --now nsp-api.service nsp-dashboard.service",
        )
        public_web = CfnParameter(
            self, "EnablePublicWebAccess", type="String", default="false",
            allowed_values=["true", "false"],
            description="Expose Caddy on HTTP and HTTPS and assign a stable public IPv4 address.",
        )
        public_web_enabled = CfnCondition(
            self, "PublicWebEnabled",
            expression=Fn.condition_equals(public_web.value_as_string, "true"),
        )
        for name, port in (("Http", 80), ("Https", 443)):
            ingress = ec2.CfnSecurityGroupIngress(
                self, f"Public{name}Ingress", group_id=security_group.security_group_id,
                ip_protocol="tcp", from_port=port, to_port=port, cidr_ip="0.0.0.0/0",
                description=f"Public {name.upper()} for Caddy",
            )
            ingress.cfn_options.condition = public_web_enabled
        web_ip = ec2.CfnEIP(self, "WebElasticIp", domain="vpc", instance_id=host.instance_id)
        web_ip.cfn_options.condition = public_web_enabled

        CfnOutput(self, "InstanceId", value=host.instance_id,
                  description="Use Systems Manager Session Manager to access the host")
        CfnOutput(self, "SecurityGroupId", value=security_group.security_group_id)
        CfnOutput(self, "PublicWebIpv4", value=web_ip.ref, condition=public_web_enabled)
