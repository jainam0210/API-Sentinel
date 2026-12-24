"""Shared API Sentinel contracts."""

from .api import ConfigInput as ConfigInput
from .api import Deleted as Deleted
from .api import Export as Export
from .api import Name as Name
from .api import Operation as Operation
from .api import Project as Project
from .api import SavedConfig as SavedConfig
from .api import SavedTarget as SavedTarget
from .api import Settings as Settings
from .api import Specification as Specification
from .api import SpecImport as SpecImport
from .api import SpecVersion as SpecVersion
from .api import TargetInput as TargetInput
from .config import AuthConfig as AuthConfig
from .config import Checks as Checks
from .config import Contract as Contract
from .config import CredentialRef as CredentialRef
from .config import InvariantSpec as InvariantSpec
from .config import Limits as Limits
from .config import RunConfig as RunConfig
from .config import Selection as Selection
from .config import Strategies as Strategies
from .config import Strategy as Strategy
from .config import Target as Target
from .results import CaseRecord as CaseRecord
from .results import Change as Change
from .results import CheckResult as CheckResult
from .results import Comparison as Comparison
from .results import CoverageReport as CoverageReport
from .results import DiffRequest as DiffRequest
from .results import Event as Event
from .results import Failure as Failure
from .results import FailureGroup as FailureGroup
from .results import OperationCoverage as OperationCoverage
from .results import OperationPerf as OperationPerf
from .results import PerfSummary as PerfSummary
from .results import RegressionReport as RegressionReport
from .results import Report as Report
from .results import RequestRecord as RequestRecord
from .results import ResponseRecord as ResponseRecord
from .results import RunSummary as RunSummary
from .results import RunWarning as RunWarning
from .results import SpecChange as SpecChange
from .results import SpecDiffReport as SpecDiffReport

CONTRACT_VERSION = "8.0.0"
