"""Strict, single-use scripted calls. No provider or store implementation."""
from copy import deepcopy
import sys
from types import ModuleType
from recorder import deny

script = []
calls = []
retrievals = []
documents = []
request = None
pending = None


class FixedRetriever:
    def retrieve(self, query, *, technical_domain):
        retrievals.append([query, technical_domain])
        if len(retrievals) != 1 or request != retrievals[-1]:
            deny("retrieval")
        return deepcopy(documents)

    def __getattr__(self, name):
        # Collection and graph discovery probe optional metadata.
        if name in ("_mock_name", "__wrapped__", "__bases__", "__test__", "__self__"):
            raise AttributeError(name)
        deny("retriever:" + name)


retriever = FixedRetriever()


def configure(query, technical_domain, sources, responses):
    global request
    from langchain_core.documents import Document
    if request is not None or calls or retrievals or script or pending:
        deny("reuse")
    request = [query, technical_domain]
    documents.extend(Document(**item) for item in sources)
    script.extend(responses)


class Model:
    def __init__(self, domain, schema, payload):
        self.domain, self.schema, self.payload = domain, schema, payload
        self.bound = False

    def with_structured_output(self, schema, *, method=None):
        if schema is not self.schema:
            deny("schema")
        if self is not pending or self.bound or method != "json_mode":
            deny("structured fallback")
        self.bound = True
        return self

    def invoke(self, messages):
        global pending
        if self is not pending or not self.bound:
            deny("unscripted")
        calls.append(dict(domain=self.domain, schema=self.schema.__name__,
                          messages=deepcopy(messages)))
        try:
            result = self.schema.model_validate(deepcopy(self.payload), strict=True)
        except Exception:
            deny("invalid payload")
        calls[-1]["output"] = result.model_dump()
        script.pop(0)
        pending = None
        return result


def get_llm(domain, fallback_direct=False):
    global pending
    if fallback_direct is not False:
        deny("direct fallback")
    if not script or pending is not None:
        deny("unscripted")
    if domain != script[0][0]:
        deny("domain")
    pending = Model(*script[0])
    return pending


def token(base_url, email, password, force_refresh=False):
    deny("authentication")


def consumed():
    if script or pending is not None:
        deny("unconsumed")


def install():
    import backend.models
    import backend.rag
    for parent, name, attrs in (
        (backend.models, "llm_factory", dict(get_llm=get_llm, _fetch_openwebui_token=token)),
        (backend.rag, "retrievers", dict(rrf_retriever=retriever)),
    ):
        full = parent.__name__ + "." + name
        module = ModuleType(full)
        vars(module).update(attrs)
        sys.modules[full] = module
        setattr(parent, name, module)
