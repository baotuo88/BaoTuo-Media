import json

import httpx
import pytest

from app.adapters.openai_compatible import Compatible
from app.services.provider_keys import AIError


@pytest.mark.parametrize('status',[401,403,429,500,307])
async def test_image_protocol_never_retries_or_redirects(status):
    requests=[]
    def upstream(req):
        requests.append(req)
        return httpx.Response(status,headers={'Location':'https://elsewhere.invalid'},text='PRIVATE')
    async with httpx.AsyncClient(base_url='https://provider.invalid/v1/',transport=httpx.MockTransport(upstream)) as client:
        with pytest.raises(AIError) as error:
            await Compatible(client,2).images('image','prompt',{'n':1},'images-b64',1024)
    assert len(requests)==1 and 'PRIVATE' not in error.value.message


async def test_bounded_image_http_response():
    async with httpx.AsyncClient(base_url='https://provider.invalid/v1/',transport=httpx.MockTransport(
        lambda req:httpx.Response(200,content=b'x'*100000))) as client:
        with pytest.raises(AIError,match='image_response_limit'):
            await Compatible(client,0).images('image','prompt',{'n':1},'images-native',1024)


async def test_protocol_preserves_missing_usage_and_all_result_slots():
    def upstream(req):
        assert json.loads(req.content)['n']==3
        return httpx.Response(200,json={'data':[{'b64_json':'AAAA'},{'url':'https://remote.invalid'},{}]})
    async with httpx.AsyncClient(base_url='https://provider.invalid/v1/',transport=httpx.MockTransport(upstream)) as client:
        result=await Compatible(client,0).images('image','prompt',{'n':3},'images-native',1024)
    assert len(result.images)==3 and result.input_tokens is None and result.output_tokens is None
