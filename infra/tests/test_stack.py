import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import aws_cdk as cdk
from aws_cdk.assertions import Match, Template
from nsp_stack import NspStack


class StackTests(unittest.TestCase):
    def test_instance_security_and_storage(self):
        template = Template.from_stack(NspStack(cdk.App(), "TestStack"))
        template.resource_count_is("AWS::EC2::Instance", 1)
        template.has_resource_properties("AWS::EC2::Instance", {
            "BlockDeviceMappings": Match.array_with([Match.object_like({
                "Ebs": Match.object_like({"Encrypted": True, "VolumeType": "gp3"}),
            })]),
        })
        template.has_resource_properties("AWS::EC2::LaunchTemplate", {
            "LaunchTemplateData": {"MetadataOptions": {"HttpTokens": "required"}},
        })
        template.has_resource_properties("AWS::EC2::SecurityGroup", {
            "SecurityGroupIngress": Match.absent(),
        })

    def test_public_web_requires_opt_in(self):
        template = Template.from_stack(NspStack(cdk.App(), "TestStack"))
        template.has_parameter("EnablePublicWebAccess", {"Default": "false"})
        template.has_condition("PublicWebEnabled", {
            "Fn::Equals": [{"Ref": "EnablePublicWebAccess"}, "true"],
        })
        template.resource_count_is("AWS::EC2::SecurityGroupIngress", 2)
        for port in (80, 443):
            template.has_resource("AWS::EC2::SecurityGroupIngress", {
                "Condition": "PublicWebEnabled",
                "Properties": {
                    "IpProtocol": "tcp", "FromPort": port, "ToPort": port,
                    "CidrIp": "0.0.0.0/0",
                },
            })
        template.has_resource("AWS::EC2::EIP", {
            "Condition": "PublicWebEnabled",
            "Properties": {"Domain": "vpc", "InstanceId": Match.any_value()},
        })
