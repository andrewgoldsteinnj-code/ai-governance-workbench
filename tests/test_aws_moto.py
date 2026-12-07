"""Optional: Cognito tokens made by moto, a local AWS simulator, checked by the app's own code.

moto is not a dependency of this repo, and this file is skipped when it is not
installed. To run it: pip install "moto[cognitoidp]" boto3 in a separate
environment, then pytest -q tests/test_aws_moto.py. What a simulator can and
cannot prove is in docs/aws-setup.md.
"""
import pytest

moto = pytest.importorskip("moto")
boto3 = pytest.importorskip("boto3")

from workbench import gauth  # noqa: E402

REGION = "us-east-1"


@pytest.fixture
def pool(monkeypatch):
    for k in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        monkeypatch.setenv(k, "testing")
    with moto.mock_aws():
        cog = boto3.client("cognito-idp", region_name=REGION)
        pid = cog.create_user_pool(PoolName="t", UsernameAttributes=["email"],
                                   AdminCreateUserConfig={"AllowAdminCreateUserOnly": True})["UserPool"]["Id"]
        # moto puts only named attributes in its tokens; real Cognito includes them all when none are named.
        cid = cog.create_user_pool_client(UserPoolId=pid, ClientName="t", GenerateSecret=False,
                                          ReadAttributes=["email", "email_verified"],
                                          ExplicitAuthFlows=["ALLOW_ADMIN_USER_PASSWORD_AUTH"])["UserPoolClient"]["ClientId"]
        yield cog, pid, cid


def tokens(cog, pid, cid, user):
    cog.admin_create_user(UserPoolId=pid, Username=user, MessageAction="SUPPRESS",
                          UserAttributes=[{"Name": "email", "Value": user}, {"Name": "email_verified", "Value": "true"}])
    cog.admin_set_user_password(UserPoolId=pid, Username=user, Password="Testing-Pass-123", Permanent=True)
    return cog.admin_initiate_auth(UserPoolId=pid, ClientId=cid, AuthFlow="ADMIN_USER_PASSWORD_AUTH",
                                   AuthParameters={"USERNAME": user, "PASSWORD": "Testing-Pass-123"})["AuthenticationResult"]


def moto_keys():
    from moto.utilities.utils import load_resource
    jwks = load_resource("cognitoidp/resources/jwks-public.json")  # the public key moto signs with
    return gauth.GoogleKeys(fetch=lambda: {k["kid"]: (int.from_bytes(gauth.b64url(k["n"]), "big"),
                                                      int.from_bytes(gauth.b64url(k["e"]), "big")) for k in jwks["keys"]})


def test_a_moto_id_token_passes_and_its_access_token_does_not(pool):
    cog, pid, cid = pool
    res = tokens(cog, pid, cid, "rev@example.test")
    issuer = f"https://cognito-idp.{REGION}.amazonaws.com/{pid}"
    keys = moto_keys()
    email, sub = gauth.verify_cognito_token(res["IdToken"], issuer, cid, keys)
    assert email == "rev@example.test" and sub
    with pytest.raises(gauth.TokenError):
        gauth.verify_cognito_token(res["AccessToken"], issuer, cid, keys)
    with pytest.raises(gauth.TokenError):
        gauth.verify_cognito_token(res["IdToken"], issuer, "another-client", keys)
