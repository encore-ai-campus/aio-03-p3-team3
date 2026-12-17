#!/usr/bin/env python3
"""CDK entry point for the NSP demonstration infrastructure."""
import aws_cdk as cdk

from nsp_stack import NspStack

app = cdk.App()
NspStack(app, "NspDemoStack")
app.synth()
