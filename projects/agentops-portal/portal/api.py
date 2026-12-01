import os
from pathlib import Path
from contextlib import asynccontextmanager
from pydantic import BaseModel, Field, ValidationError
from uuid import UUID
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import FileResponse, Response, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from .packages import inspect_archive, generate_package, catalog, MAX_UPLOAD
from .store import MemoryStore, LakebaseStore


def create_app(store=None):
    local = os.environ.get('PORTAL_LOCAL_MODE') == 'true'
    if local and os.environ.get('DATABRICKS_APP_NAME'):
        raise RuntimeError('Local mode cannot be used in a deployed Databricks App')
    @asynccontextmanager
    async def lifespan(app):
        app.state.store = store or (MemoryStore() if local else await run_in_threadpool(LakebaseStore))
        try:
            yield
        finally:
            if hasattr(app.state.store, 'pool'):
                await run_in_threadpool(app.state.store.pool.close)
    app = FastAPI(title='AgentOPS onboarding portal', lifespan=lifespan)

    def owner(request):
        if local:
            return 'local-developer'
        identity = request.headers.get('x-forwarded-user')
        if not identity:
            raise HTTPException(401, 'Databricks Apps authenticated user identity required')
        return identity

    @app.middleware('http')
    async def same_origin(request, call_next):
        if request.method not in ('GET', 'HEAD', 'OPTIONS'):
            from urllib.parse import urlsplit
            origin = request.headers.get('origin')
            host = request.headers.get('x-forwarded-host', request.headers.get('host'))
            if origin and urlsplit(origin).netloc != host:
                return JSONResponse({'detail': 'Cross-origin writes are not allowed'}, status_code=403)
        response = await call_next(request)
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Cache-Control'] = 'no-store'
        return response

    @app.exception_handler(ValueError)
    async def invalid(request, exc):
        return JSONResponse({'detail': str(exc)}, status_code=422)

    @app.exception_handler(KeyError)
    async def missing(request, exc):
        return JSONResponse({'detail': 'Draft not found'}, status_code=404)

    def draft(request, key):
        try:
            UUID(key)
        except ValueError:
            raise HTTPException(404, 'Draft not found')
        return app.state.store.get(owner(request), key)

    async def bounded_body(request, limit):
        data = bytearray()
        async for part in request.stream():
            data.extend(part)
            if len(data) > limit:
                raise HTTPException(413, 'Request exceeds size limit')
        return bytes(data)

    @app.get('/api/catalog')
    def get_catalog(request: Request):
        owner(request)
        return {**catalog(), 'storage': 'temporary local memory' if local else 'Lakebase', 'pipeline_enabled': False}

    @app.post('/api/drafts')
    async def upload(request: Request):
        identity = owner(request)
        archive = await bounded_body(request, MAX_UPLOAD)
        files, targets = await run_in_threadpool(inspect_archive, archive)
        key = await run_in_threadpool(app.state.store.create, identity, archive)
        return {'id': key, 'targets': targets, 'files': sorted(files), 'version': 0}

    @app.get('/api/drafts/{key}')
    def get_draft(key: str, request: Request):
        row = draft(request, key)
        return {'id': key, 'version': len(row['revisions']),
                'definition': row['revisions'][-1] if row['revisions'] else None,
                'targets': inspect_archive(row['archive'])[1]}

    class DefinitionRequest(BaseModel):
        definition: dict
        expected_version: int = Field(default=0, ge=0, strict=True)

    async def definition_request(request):
        try:
            return DefinitionRequest.model_validate_json(await bounded_body(request, 2 * 1024 * 1024)).model_dump()
        except ValidationError as exc:
            raise HTTPException(422, 'Provide a definition object and nonnegative expected_version') from exc

    @app.post('/api/drafts/{key}/validate')
    async def validate(key: str, request: Request):
        payload = await definition_request(request)
        row = await run_in_threadpool(draft, request, key)
        _, config, report = await run_in_threadpool(generate_package, row['archive'], payload['definition'])
        return {'config': config, **report}

    @app.post('/api/drafts/{key}/revisions')
    async def save(key: str, request: Request):
        payload = await definition_request(request)
        row = await run_in_threadpool(draft, request, key)
        await run_in_threadpool(generate_package, row['archive'], payload['definition'])
        version = await run_in_threadpool(app.state.store.save, owner(request), key, payload['definition'], payload['expected_version'])
        return {'version': version}

    @app.get('/api/drafts/{key}/package')
    def download(key: str, request: Request):
        row = draft(request, key)
        if not row['revisions']:
            raise HTTPException(409, 'Save a validated revision before downloading')
        package, _, _ = generate_package(row['archive'], row['revisions'][-1])
        return Response(package, media_type='application/zip', headers={'Content-Disposition': 'attachment; filename="agentops-team.zip"'})

    static = Path(__file__).parent / 'static'
    app.mount('/static', StaticFiles(directory=static), name='static')
    @app.get('/')
    def index():
        return FileResponse(static / 'index.html')
    return app
