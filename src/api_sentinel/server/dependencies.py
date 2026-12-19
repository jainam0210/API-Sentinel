from typing import Annotated

from fastapi import Depends, Request

from api_sentinel.store.repo import Repository

from .runs import Supervisor
from .services import Services


def repository(request: Request) -> Repository:
    repo: Repository = request.app.state.repository
    return repo


def supervisor(request: Request) -> Supervisor:
    runs: Supervisor = request.app.state.supervisor
    return runs


def services(request: Request) -> Services:
    result: Services = request.app.state.services
    return result


Repo = Annotated[Repository, Depends(repository)]
WorkerRuns = Annotated[Supervisor, Depends(supervisor)]
UseCases = Annotated[Services, Depends(services)]
