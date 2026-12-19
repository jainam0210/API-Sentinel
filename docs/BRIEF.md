## 4. What Is API Sentinel?

API Sentinel is an automated API testing, contract validation, regression detection and software reliability engineering platform.

A developer should be able to provide:

- An OpenAPI specification.
- A target API environment that they are authorized to test.
- Optional authentication configuration.
- Optional testing preferences.

API Sentinel should automatically:

- Understand the API specification.
- Discover documented endpoints and operations.
- Analyze request and response schemas.
- Generate valid and invalid test inputs.
- Explore boundary conditions.
- Execute generated tests.
- Validate responses.
- Detect contract violations.
- Discover unexpected failures.
- Minimize failing test cases.
- Test interconnected API operations.
- Compare API behaviour across versions.
- Identify breaking contract changes.
- Produce reproducible test reports.
- Integrate into automated development workflows.

The primary objective is to discover API defects that developers may not have anticipated or manually written tests for.

API Sentinel should be usable both as an interactive application and as an automated developer tool.

## 5. Motivation

Conventional API testing often requires developers to manually create test cases.

For example, consider an API endpoint:

`POST /api/users`

A developer might manually test:

- Creating a valid user.
- Creating a user with an invalid email.
- Creating a user without a required field.

However, many additional failure cases may exist:

- Empty strings.
- Extremely long strings.
- Unicode characters.
- Unexpected null values.
- Invalid nested objects.
- Boundary numerical values.
- Duplicate resources.
- Unexpected content types.
- Invalid authentication.
- Incorrect response schemas.
- Inconsistent behaviour across related operations.

Manually identifying every relevant combination is difficult.

API Sentinel should use structured specifications, property-based testing, stateful testing and automated validation to explore these possibilities systematically.

The application should help answer questions such as:

- Does this API behave according to its documented specification?
- Are there inputs that unexpectedly produce server errors?
- Are required response fields missing?
- Does the API accept invalid requests?
- Do related endpoints behave consistently?
- Has a recent code change introduced a regression?
- Will a new API version break existing clients?
- Can an observed failure be reproduced with a smaller input?
- Has API latency significantly deteriorated?

## 6. Target Users

Potential users include:

- Backend developers.
- Full-stack developers.
- Software testing engineers.
- DevOps engineers.
- API maintainers.
- Open-source contributors.
- Students developing backend projects.
- Developers working with AI-generated code.
- Small engineering teams.

The initial product should focus on individual developers and small projects.

Enterprise account management, commercial billing, organization administration and complex multi-tenant infrastructure are not required.

## 7. Intended User Experience

A typical workflow should be:

1. Open API Sentinel.
2. Create or select an API project.
3. Upload or import an OpenAPI specification.
4. Configure the authorized target environment.
5. Configure authentication if necessary.
6. Review discovered endpoints.
7. Select the desired testing strategy.
8. Configure test limits and execution parameters.
9. Start an automated test run.
10. Observe live testing progress.
11. Review discovered failures.
12. Inspect minimized reproducible requests.
13. Review contract violations and performance measurements.
14. Compare results with previous runs.
15. Export reports.
16. Optionally integrate the same tests into CI/CD.

The application should make automated API testing accessible without requiring the user to manually write a large test suite.

## 8. Complete Functional Scope

The following major feature categories form the intended functional scope.

Do not silently remove them.

### 8.1 API project management

Support:

- Creating API testing projects.
- Managing multiple API specifications.
- Configuring target environments.
- Saving testing configurations.
- Maintaining historical test runs.
- Associating specifications with API versions.
- Refreshing or replacing specifications.
- Deleting obsolete projects and results.

Possible environments include:

- Local development.
- Dedicated testing environments.
- Staging environments.

Production environments should not be targeted by destructive or high-volume tests.

### 8.2 OpenAPI specification ingestion

Support importing specifications through:

- Local YAML files.
- Local JSON files.
- OpenAPI specification URLs.
- Pasted specification content where practical.

Investigate support for:

- OpenAPI 3.0.
- OpenAPI 3.1.
- Swagger/OpenAPI 2.0, where supported by the selected libraries.

The ingestion pipeline should extract:

- API metadata.
- Server URLs.
- Endpoints.
- HTTP methods.
- Path parameters.
- Query parameters.
- Headers.
- Cookies.
- Request bodies.
- Content types.
- Response schemas.
- Expected status codes.
- Authentication schemes.
- Required and optional fields.
- Schema references.
- Schema constraints.
- Examples.
- Links between operations where available.

The application should validate imported specifications and provide useful errors for malformed or unsupported definitions.

Publish an honest specification compatibility matrix.

External schema references must be resolved safely and subject to appropriate network and filesystem restrictions.

### 8.3 Endpoint exploration

Provide an interactive API explorer displaying:

- Available endpoints.
- HTTP methods.
- Endpoint descriptions.
- Request parameters.
- Request schemas.
- Response schemas.
- Expected status codes.
- Authentication requirements.
- Test coverage.
- Historical failures.

Users should be able to select:

- Individual endpoints.
- Groups of endpoints.
- HTTP methods.
- Tags.
- Entire specifications.

### 8.4 Automatic test generation

Automatically generate test cases from OpenAPI definitions.

The generation engine should understand:

- Strings.
- Integers.
- Floating-point numbers.
- Booleans.
- Arrays.
- Objects.
- Enumerations.
- Nested structures.
- Required fields.
- Optional fields.
- Nullable values.
- Numerical ranges.
- String length constraints.
- Array length constraints.
- Regular expression constraints.
- Supported schema composition mechanisms.

Potential schema composition features include:

- allOf.
- anyOf.
- oneOf.
- Additional properties.
- Recursive references, within reasonable limits.

Use mature schema-based generation and property-based testing libraries rather than unnecessarily implementing generic schema generators from scratch.

The project should distinguish supported constraints from unsupported or partially supported constraints.

### 8.5 Property-based testing

Property-based testing is a central technical feature.

Rather than relying exclusively on manually defined examples, generate diverse inputs that satisfy or intentionally violate schema constraints.

Potential properties include:

- Valid requests should not unexpectedly cause server errors.
- Responses should conform to documented schemas.
- Response status codes should be documented where applicable.
- Responses should use expected content types.
- Required response fields should be present.
- Invalid inputs should be rejected according to the API's documented behaviour.
- Authentication requirements should be respected.
- Explicitly configured business invariants should hold.

The application should support:

- Configurable generation budgets.
- Reproducible random seeds.
- Multiple generation strategies.
- Failure reproduction.
- Failure minimization.
- Test execution limits.
- Configurable properties and checks.

Hypothesis and Schemathesis are strong candidates.

Do not claim that generic property-based testing can automatically infer every business invariant.

Provide a mechanism for user-defined invariants where practical.

### 8.6 Boundary and negative testing

Generate inputs targeting important edge cases.

Examples include:

- Minimum and maximum values.
- Values immediately outside allowed ranges.
- Empty strings.
- Minimum and maximum string lengths.
- Empty arrays.
- Oversized arrays within configured limits.
- Missing required fields.
- Unexpected null values.
- Invalid enumeration values.
- Invalid data types.
- Unexpected additional fields.
- Unicode strings.
- Invalid date formats.
- Invalid UUID formats.
- Incorrect content types.
- Malformed requests within safe testing boundaries.

The system should distinguish:

- Valid positive tests.
- Invalid negative tests.
- Boundary tests.
- User-defined tests.

An invalid request returning a documented client error should generally be considered a successful negative test, not an API failure.

### 8.7 Stateful API testing

This is another important differentiating feature.

Many API operations depend on the results of previous operations.

For example:

    POST /users
        -> Extract generated user ID

    GET /users/{id}
        -> Verify the resource exists

    PATCH /users/{id}
        -> Update the resource

    GET /users/{id}
        -> Verify the update

    DELETE /users/{id}
        -> Delete the resource

    GET /users/{id}
        -> Verify expected post-deletion behaviour

API Sentinel should support testing sequences of related operations.

Potential capabilities include:

- OpenAPI Links-based operation relationships.
- Resource identifier extraction.
- Response-to-request parameter propagation.
- Configurable operation dependencies.
- CRUD lifecycle testing.
- State machine-based testing.
- Sequence generation.
- Sequence replay.
- Resource cleanup.
- Stateful failure minimization where supported.
- User-defined operation relationships.

Automatically inferred relationships must be treated as heuristics unless explicitly established by the specification or user configuration.

Do not assume every API follows conventional CRUD semantics.

Stateful testing should run only against authorized test environments with suitable cleanup or reset mechanisms.

### 8.8 API contract validation

Validate API behaviour against the provided specification.

Detect issues such as:

- Unexpected HTTP status codes.
- Undocumented responses.
- Missing required response fields.
- Incorrect response field types.
- Invalid enumeration values.
- Invalid response structures.
- Unexpected null values.
- Incorrect content types.
- Response schema violations.
- Header-related contract violations where documented.
- Requests being accepted or rejected inconsistently with documented expectations.

The system should distinguish:

- Confirmed contract violations.
- Potential implementation defects.
- Specification ambiguities.
- Unsupported validation cases.
- Environmental failures.

A mismatch between implementation and specification does not necessarily establish whether the implementation or the specification is incorrect.

The application should communicate this distinction clearly.

### 8.9 Failure detection and classification

Failures should be categorized rather than displayed as an undifferentiated list.

Potential categories include:

- Unexpected server errors.
- Response schema violations.
- Undocumented status codes.
- Invalid input acceptance.
- Authentication-related failures.
- Stateful consistency violations.
- Business invariant violations.
- Timeout failures.
- Connection failures.
- Performance regressions.
- Specification errors.
- Test environment errors.

Failures should retain:

- Endpoint.
- HTTP method.
- Test category.
- Request parameters.
- Request body.
- Relevant request headers, with secrets redacted.
- Response status.
- Relevant response body.
- Response headers.
- Error details.
- Reproduction seed.
- Timestamp.
- Specification version.
- Test configuration.
- Execution duration.

Similar failures should be grouped where practical.

Avoid counting hundreds of equivalent failures as hundreds of unique discovered defects.

### 8.10 Failure minimization

When a generated input causes a failure, attempt to minimize it into a smaller reproducible example.

For instance, a failure triggered by a large nested JSON object might ultimately be caused by a single empty field.

The minimized failure should be easier for a developer to understand and reproduce.

Expected functionality includes:

- Hypothesis-based shrinking where applicable.
- Original failing request.
- Minimized failing request.
- Failure reproduction.
- Reproducible seed or test case.
- Comparison between original and minimized inputs.
- Export as cURL.
- Export as a structured test case.
- Optional generated Python regression test.

Stateful or non-deterministic failures may not always shrink reliably.

The application should explicitly report whether minimization succeeded.

### 8.11 Regression testing

Support comparing API behaviour across multiple test runs or environments.

Possible comparisons include:

- Previous implementation versus current implementation.
- API version A versus API version B.
- Development environment versus staging environment.
- Baseline test run versus a later test run.

Detect changes such as:

- Previously passing tests now failing.
- Previously failing tests now passing.
- New response schema violations.
- Changed response status codes.
- Unexpected response structure changes.
- Changed invariant behaviour.
- Significant latency changes.

Regression comparisons should use reproducible test cases where possible.

Support configurable normalization of volatile response fields such as:

- Timestamps.
- Generated identifiers.
- Request IDs.
- Session tokens.
- Randomly generated values.

Avoid incorrectly reporting expected dynamic values as regressions.

### 8.12 API specification diff and breaking change detection

Compare two versions of an OpenAPI specification.

Potential breaking changes include:

- Removed endpoints.
- Removed HTTP methods.
- Newly required request parameters.
- Newly required request fields.
- Removed supported request content types.
- Narrowed input constraints.
- Removed enumeration values accepted in requests.
- Incompatible parameter type changes.
- Removed response fields expected by clients.
- Changed response field types.
- Authentication requirement changes.
- Removed documented response variants.

Also identify compatible or potentially compatible changes.

Examples may include:

- Added endpoints.
- Added optional request fields.
- Expanded accepted input ranges.

Breaking-change classification must account for the direction of compatibility.

A change that is compatible for requests may not be compatible for responses.

Investigate mature OpenAPI diff libraries such as oasdiff or appropriate alternatives.

Do not unnecessarily reimplement the entire OpenAPI compatibility specification.

Provide:

- Human-readable change summaries.
- Severity classification.
- Affected endpoints.
- Old and new schema information.
- Compatibility explanations.
- Machine-readable diff reports.
- CI-compatible failure thresholds.

### 8.13 Authentication support

Support common API authentication mechanisms, including:

- Bearer tokens.
- API keys.
- Basic authentication.
- Configurable custom headers.

Investigate OAuth2 and token refresh support where practical.

Authentication credentials must:

- Never appear unredacted in reports.
- Never be committed to Git.
- Never appear in generated cURL commands without explicit authorization.
- Never be included in unnecessary logs.
- Be stored securely or supplied through environment variables.

Support testing documented authentication behaviour where appropriate.

The project is not intended to be an authentication bypass or penetration testing platform.

### 8.14 Performance measurement

Collect useful API performance measurements during testing.

Potential metrics include:

- Request latency.
- Minimum latency.
- Maximum latency.
- Mean latency.
- Median latency.
- P95 latency.
- P99 latency where the sample size is sufficient.
- Error rate.
- Timeout rate.
- Requests per second under configured test conditions.

Support:

- Endpoint-level performance summaries.
- Historical latency comparisons.
- Configurable performance thresholds.
- Performance regression alerts.
- Limited, controlled concurrency.
- Reproducible measurement configurations.

Property-based testing and load testing have different objectives.

Do not present ordinary generated test execution as a comprehensive load-testing benchmark.

A controlled performance testing mode may be included where useful, with explicit concurrency, rate and duration limits.

### 8.15 Test execution engine

The execution engine should support:

- Configurable test budgets.
- Endpoint selection.
- Test strategy selection.
- Reproducible seeds.
- Request timeouts.
- Run time limits.
- Rate limiting.
- Controlled concurrency.
- Cancellation.
- Progress reporting.
- Failure collection.
- Result persistence.
- Graceful interruption.
- Appropriate handling of network failures.
- Distinguishing infrastructure errors from API defects.

Potential execution strategies include:

- Positive schema-based tests.
- Negative schema-based tests.
- Boundary tests.
- Property-based tests.
- Stateful tests.
- Regression tests.
- Performance measurement.

A run should be traceable to its exact configuration and specification version.

Avoid introducing a separate distributed task execution infrastructure unless genuinely necessary.

Pulse will independently address distributed task scheduling.

### 8.16 Interactive dashboard

Provide a modern, polished developer-oriented dashboard.

Suggested views include:

**Project overview**

- Imported specifications.
- Configured environments.
- API versions.
- Historical test runs.
- Recent failures.

**API explorer**

- Endpoints.
- Methods.
- Request schemas.
- Response schemas.
- Authentication requirements.

**Test configuration**

- Selected endpoints.
- Generation strategies.
- Test budgets.
- Authentication.
- Concurrency.
- Rate limits.
- Stateful testing configuration.

**Live execution**

- Current test status.
- Completed tests.
- Passing tests.
- Failing tests.
- Current endpoint.
- Elapsed time.
- Failure notifications.
- Cancellation controls.

**Results dashboard**

- Test summaries.
- Endpoint-level results.
- Failure categories.
- Unique failure groups.
- Contract violations.
- Latency distributions.
- Coverage information.

**Failure inspector**

- Original request.
- Minimized request.
- Response.
- Contract violation.
- Reproduction instructions.
- cURL export.
- Related historical failures.

**Regression comparison**

- New failures.
- Resolved failures.
- Persistent failures.
- Behaviour changes.
- Performance changes.

**Specification comparison**

- Added operations.
- Removed operations.
- Modified schemas.
- Breaking changes.
- Compatibility explanations.

The dashboard should integrate these workflows coherently rather than behave like a collection of disconnected pages.

### 8.17 Test coverage reporting

Provide meaningful API coverage metrics.

Potential metrics include:

- Documented endpoints tested.
- HTTP operations tested.
- Request parameters exercised.
- Response status codes observed.
- Schema constraints exercised where measurable.
- Stateful operation relationships tested.
- Positive and negative test coverage.

Clearly distinguish API specification coverage from source code coverage.

Testing every documented endpoint does not imply that every internal code path has been exercised.

### 8.18 CLI interface

API Sentinel should be usable without opening the graphical application.

Potential commands include:

    api-sentinel validate openapi.yaml
    api-sentinel test openapi.yaml --base-url http://localhost:8000
    api-sentinel test openapi.yaml --seed 42 --max-examples 100
    api-sentinel diff old.yaml new.yaml
    api-sentinel replay failure.json
    api-sentinel compare baseline.json current.json
    api-sentinel report run-id

The exact command structure can be selected during implementation.

The CLI should support:

- Configuration files.
- Environment variables.
- Reproducible test execution.
- Appropriate exit codes.
- Machine-readable output.
- Human-readable summaries.
- Report export.
- CI integration.

### 8.19 CI/CD integration

Provide straightforward integration with GitHub Actions and other compatible CI systems.

A typical workflow could:

- Start a test API.
- Wait for its health endpoint.
- Load the OpenAPI specification.
- Execute API Sentinel.
- Validate contracts.
- Detect regressions.
- Check for breaking specification changes.
- Generate reports.
- Upload reports as CI artifacts.
- Fail the pipeline when configured thresholds are exceeded.

Potential failure policies include:

- Any unexpected server error.
- Confirmed contract violations.
- Newly introduced regressions.
- Breaking specification changes.
- Configured performance threshold violations.

Provide reusable examples and documentation.

### 8.20 Reporting and export

Support useful output formats such as:

- JSON.
- Markdown.
- HTML.
- JUnit XML.
- SARIF, if appropriate for CI annotations.
- CSV for suitable tabular measurements.

Reports should include:

- API project information.
- Specification version.
- Target environment.
- Test configuration.
- Test execution summary.
- Endpoint coverage.
- Failure classifications.
- Unique discovered failures.
- Reproduction instructions.
- Performance measurements.
- Regression comparisons.
- Breaking specification changes.
- Relevant limitations.

Choose practical report formats based on developer workflows.

All sensitive information must be redacted appropriately.

## 9. Technical Contribution and Differentiation

API Sentinel must not become merely a graphical wrapper around Schemathesis.

Mature testing libraries should be used as foundational components, but the application should provide meaningful engineering beyond simply invoking them.

Potential areas of original engineering include:

- Unified test orchestration.
- Test strategy configuration.
- Failure normalization and grouping.
- Cross-run regression analysis.
- Reproducible failure management.
- Stateful workflow configuration.
- Specification-aware coverage analysis.
- Historical API reliability tracking.
- Combined contract and behavioural regression analysis.
- Explainable failure classification.
- Integrated developer workflows.
- Comparative defect detection evaluation.

The final project should clearly identify:

- Which capabilities are provided by existing libraries.
- Which components we implemented ourselves.
- What engineering value our integration and additional algorithms provide.

Do not claim to have implemented Hypothesis, Schemathesis or an entire property-based testing engine from scratch if we use those libraries.

## 10. Focused Competitor Research

Before finalizing the architecture, conduct brief and targeted research into relevant existing tools.

Potential tools include:

- Postman.
- Bruno.
- Insomnia.
- Schemathesis.
- RESTler.
- Dredd.
- Pact.
- Karate.
- REST Assured.
- oasdiff.
- Optic.
- EvoMaster.
- k6.

Research should establish:

- Existing API testing workflows.
- Automatic test generation capabilities.
- Stateful testing support.
- Contract validation approaches.
- Regression testing approaches.
- Breaking change detection.
- Reporting capabilities.
- Useful open-source libraries.
- Opportunities for differentiation.

The goal is not to outperform every established commercial testing platform.

The goal is to build a cohesive, technically credible developer tool combining automated defect discovery, reproducibility, regression tracking and contract analysis.

Avoid spending excessive time researching competing products.

## 11. Provisional Technology Stack

The suggested stack is:

| Component | Candidate technology |
|---|---|
| Backend language | Python |
| Backend framework | FastAPI |
| Property-based testing | Hypothesis |
| OpenAPI-driven testing | Schemathesis |
| HTTP client | HTTPX or the transport required by the selected testing engine |
| Schema validation | JSON Schema libraries |
| Data validation | Pydantic |
| Specification parsing | Appropriate OpenAPI parsing libraries |
| Specification comparison | oasdiff or suitable alternatives |
| Database | SQLite or PostgreSQL |
| Database access | SQLAlchemy or a simpler appropriate alternative |
| CLI | Typer or Click |
| Frontend | React |
| Frontend language | TypeScript |
| Frontend tooling | Vite |
| Charts | Recharts or Plotly |
| Live updates | Server-Sent Events or WebSockets |
| Backend testing | pytest |
| Frontend testing | Vitest and Playwright where appropriate |
| Packaging | Docker |
| CI/CD | GitHub Actions |

These technologies are provisional.

Select the most efficient stack based on:

- Current library capabilities.
- Compatibility.
- Development speed.
- Maintainability.
- Testing requirements.
- Resource consumption.
- Functional completeness.

A modular monolith is likely sufficient.

Avoid unnecessary microservices, message brokers and distributed infrastructure.

Pin compatible dependency versions after verifying their actual APIs.

Do not rely on outdated examples for rapidly evolving libraries such as Schemathesis.

## 12. Suggested Architecture

A potential high-level architecture is:

    OpenAPI Specification
              |
      Specification Parser
              |
       Operation Registry
              |
      Test Strategy Engine
              |
      Test Case Generation
              |
        Test Execution Engine
              |
      Response Validation
              |
      Failure Classification
              |
       Failure Minimization
              |
       Result Persistence
              |
       Regression Analysis
              |
      Reporting and Metrics
              |
       Backend API / CLI
              |
      Interactive Dashboard

Specification comparison can operate as a complementary subsystem.

Potential backend modules include:

- Project management.
- Specification ingestion.
- Schema resolution.
- Endpoint discovery.
- Test configuration.
- Generation strategies.
- Property-based testing integration.
- Stateful testing.
- Authentication.
- Execution orchestration.
- Response validation.
- Failure classification.
- Failure deduplication.
- Reproduction.
- Regression analysis.
- Specification comparison.
- Performance metrics.
- Coverage reporting.
- Persistence.
- Export.
- CLI.
- Security.

The graphical interface and CLI should share the same underlying testing engine.

Avoid maintaining separate implementations of core testing logic.

## 13. Data Model

Design a practical persistent data model covering entities such as:

- API project.
- API specification.
- Specification version.
- Target environment.
- Authentication configuration reference.
- API operation.
- Test configuration.
- Test run.
- Generated test case.
- Test result.
- Failure group.
- Minimized reproduction.
- Performance measurement.
- Regression comparison.
- Specification comparison.
- Exported report.

The system should retain sufficient information to reproduce and compare test runs.

Avoid storing unnecessary large response bodies indefinitely.

Consider:

- Configurable response retention.
- Payload size limits.
- Secret redaction.
- Historical result cleanup.
- Schema versioning.
- Database migrations where appropriate.

## 14. Security and Responsible Testing

API Sentinel is intended exclusively for authorized API testing.

It must not be designed as an unrestricted public API scanner.

### 14.1 Target authorization

The application should:

- Require explicit target configuration.
- Make the user confirm authorization to test the target.
- Clearly distinguish local, staging and production environments.
- Provide safe defaults.
- Avoid automatically discovering and testing unrelated hosts.

### 14.2 Destructive operations

Generated POST, PUT, PATCH and DELETE requests may modify data.

Provide:

- Explicit destructive-operation controls.
- Endpoint and method allowlists.
- Dedicated test environment recommendations.
- Resource cleanup where supported.
- Clear warnings before stateful testing.
- Configurable test data isolation.

Do not assume that GET requests are always harmless.

### 14.3 Resource controls

Enforce:

- Request rate limits.
- Concurrency limits.
- Request timeouts.
- Maximum execution durations.
- Payload size limits.
- Maximum response sizes.
- Cancellation.
- Bounded test generation.

Avoid uncontrolled traffic generation.

### 14.4 Network and specification security

Consider:

- Server-side request forgery risks.
- Unsafe redirects.
- DNS rebinding where applicable.
- External OpenAPI references.
- Untrusted specification content.
- Unexpected access to internal services.
- Cloud metadata endpoints.
- Local filesystem access.

Since local API testing is an intended use case, network protections should distinguish explicitly authorized local targets from arbitrary untrusted URLs.

The application should not blindly follow URLs embedded inside imported specifications.

### 14.5 Credential protection

Ensure:

- Credentials are redacted from logs.
- Authentication tokens are not stored unnecessarily.
- Sensitive response fields can be redacted.
- Secrets are not included in exported reports.
- Generated reproduction commands do not expose credentials by default.
- Environment variables or secure local configuration are supported.

### 14.6 Frontend security

Protect against:

- Unsafe rendering of API responses.
- Untrusted HTML.
- Script injection.
- Malicious specification descriptions.
- Unsafe Markdown rendering.

Do not expose the local dashboard publicly without appropriate authentication and access controls.

Security should be practical and proportionate to the project.

## 15. AI Requirements

API Sentinel should not require AI APIs for its core functionality.

This is intentional.

The project should primarily demonstrate:

- Automated testing.
- Property-based testing.
- State machines.
- Schema validation.
- Regression analysis.
- Software reliability.
- Backend engineering.
- Data persistence.
- Experimental evaluation.

Optional AI-generated failure explanations may be considered if they provide meaningful value.

However:

- AI must not determine whether a deterministic contract check passed.
- AI must not replace schema validation.
- AI must not fabricate root causes.
- AI must not be required for running tests.

Paid AI APIs must not become a dependency.

The complete core application should work without an LLM API key.

Avoid adding AI simply to make the project appear more sophisticated.

## 16. Demonstration APIs and Evaluation Dataset

A major part of the project should be objective evaluation.

Create a controlled demonstration API containing intentionally introduced defects.

Potential defects include:

- Boundary values causing unexpected server errors.
- Missing required response fields.
- Incorrect response data types.
- Invalid inputs being accepted.
- Inconsistent resource updates.
- Incorrect deletion behaviour.
- Incorrect documented status codes.
- Authentication enforcement inconsistencies.
- Broken pagination behaviour.
- Stateful workflow inconsistencies.
- Unexpected response content types.
- Introduced latency regressions.
- Breaking changes between API versions.

Maintain a ground-truth defect manifest.

Each defect should have:

- Unique identifier.
- Description.
- Affected endpoint.
- Expected behaviour.
- Defective behaviour.
- Relevant input conditions.
- Expected detection mechanism.

Provide a correct baseline API and one or more deliberately defective versions.

The evaluation should distinguish unique seeded defects from repeated observations of the same defect.

Where practical, also test a suitable existing open-source API in an isolated local environment.

Do not send automated tests to public services without explicit authorization.

## 17. Testing Requirements

Meaningful automated testing is mandatory.

### 17.1 Specification ingestion tests

Test:

- Valid YAML specifications.
- Valid JSON specifications.
- Invalid specifications.
- Missing fields.
- Supported schema references.
- Unsupported schema constructs.
- External reference restrictions.
- Specification version handling.

### 17.2 Test generation tests

Test:

- Valid generated inputs.
- Invalid generated inputs.
- Boundary conditions.
- Nested objects.
- Enumerations.
- Required fields.
- Optional fields.
- Schema composition.
- Reproducibility.

### 17.3 Contract validation tests

Test:

- Valid responses.
- Invalid response schemas.
- Missing required fields.
- Unexpected response types.
- Incorrect content types.
- Undocumented status codes.
- Expected negative responses.

### 17.4 Stateful testing tests

Test:

- Resource creation.
- Identifier propagation.
- Resource retrieval.
- Resource updates.
- Resource deletion.
- Sequence failures.
- Sequence reproduction.
- Cleanup behaviour.

### 17.5 Failure handling tests

Test:

- Failure classification.
- Failure grouping.
- Duplicate failure detection.
- Failure minimization.
- Reproduction exports.
- Non-deterministic failure handling.

### 17.6 Regression tests

Test:

- New failures.
- Resolved failures.
- Persistent failures.
- Volatile response normalization.
- Behavioural changes.
- Performance changes.

### 17.7 Specification comparison tests

Test:

- Removed endpoints.
- Added endpoints.
- Newly required fields.
- Changed parameter types.
- Changed response types.
- Compatible changes.
- Breaking changes.

### 17.8 Execution engine tests

Test:

- Timeouts.
- Cancellation.
- Rate limiting.
- Concurrency limits.
- Run budgets.
- Progress reporting.
- Interrupted execution.
- Persistence.
- Network failures.

### 17.9 Security tests

Test:

- Credential redaction.
- Sensitive report fields.
- Unauthorized target restrictions.
- Unsafe external references.
- Unsafe redirects.
- Oversized payload handling.
- Untrusted response rendering.

### 17.10 Frontend and end-to-end tests

Verify important workflows:

- Creating a project.
- Importing a specification.
- Configuring a test run.
- Starting and cancelling a run.
- Reviewing results.
- Inspecting a failure.
- Replaying a failure.
- Comparing specifications.
- Comparing historical runs.
- Exporting reports.

Use deterministic fixtures and mock services where appropriate.

Do not make automated tests dependent on paid services.

## 18. Benchmarking and Experimental Evaluation

The project must include actual reproducible experiments.

### 18.1 Defect discovery effectiveness

Compare approaches such as:

- A manually defined baseline test suite.
- Random schema-valid input generation.
- Property-based testing.
- Boundary and negative testing.
- Stateful testing.

Measure:

- Number of unique seeded defects detected.
- Defect detection recall.
- False-positive rate.
- Number of requests required.
- Time to first failure.
- Time to detect each defect.
- Total execution time.

Use fair, documented test budgets.

Do not intentionally weaken the manual baseline merely to make the automated approach appear superior.

### 18.2 Failure minimization

Measure:

- Original failing input size.
- Minimized failing input size.
- Reduction percentage.
- Number of shrinking attempts where available.
- Minimization time.
- Successful reproduction rate.

Include examples showing how shrinking improves debugging.

### 18.3 Stateful testing effectiveness

Compare:

- Independent endpoint testing.
- Stateful operation sequence testing.

Measure:

- Stateful defects discovered.
- Sequence coverage.
- Failure reproduction rate.
- Execution overhead.

### 18.4 Regression detection

Evaluate whether API Sentinel correctly identifies known behavioural changes between baseline and modified APIs.

Measure:

- True detected regressions.
- Missed regressions.
- False-positive regressions.
- Correct handling of volatile response fields.

### 18.5 Breaking change detection

Use controlled OpenAPI specification versions with known compatible and incompatible changes.

Measure:

- Breaking change detection precision.
- Recall.
- Classification accuracy.
- Unsupported or ambiguous changes.

Clearly identify when results reflect an integrated third-party diff engine rather than an original algorithm.

### 18.6 Execution performance

Measure:

- Test generation throughput.
- Request execution throughput.
- Test orchestration overhead.
- Memory consumption.
- Result persistence overhead.
- Report generation time.
- Performance under different configured concurrency levels.

### 18.7 Benchmark methodology

All benchmark results must include:

- Hardware information.
- Operating system.
- Dependency versions.
- Test API configuration.
- Dataset or fixture information.
- Random seeds.
- Execution limits.
- Number of trials.
- Measurement methodology.
- Reproduction instructions.
- Known limitations.

Do not fabricate results.

Do not present illustrative numbers as measured performance.

## 19. User Interface Design

The application should have a polished, cohesive developer-tool interface.

A possible layout includes:

    Sidebar
    ├── Projects
    ├── API Explorer
    ├── Test Runs
    ├── Failures
    ├── Regressions
    ├── Specification Diff
    ├── Reports
    └── Settings

The interface should emphasize:

- Clear API operation navigation.
- Readable request and response bodies.
- Syntax-highlighted JSON.
- Meaningful status indicators.
- Clear failure explanations.
- Reproduction controls.
- Useful charts.
- Efficient comparison views.
- Accessible error messages.

Avoid generic dashboard filler.

Do not spend disproportionate development time on visual effects, animations or decorative elements.

The application should be desktop-oriented and responsive where practical.

A native mobile application is not required.

## 20. Integration With Other Portfolio Projects

API Sentinel should be independently usable.

However, it may also be useful for testing:

- CodeAtlas.
- Pulse.
- QueryLens.
- ModelWatch.
- ResumeForge, if developed.
- SignalClip, if developed.
- CloudForge, if developed.

Potentially demonstrate API Sentinel against CodeAtlas if its API specification and test environment are suitable.

Do not modify other projects merely to force an integration.

Do not make API Sentinel dependent on another portfolio project.

## 21. Student Benefits and Cost Constraints

I prefer free and open-source development tools.

API Sentinel should not require paid services.

Potentially useful existing benefits include:

- GitHub Student Developer Pack.
- GitHub Actions.
- GitHub Codespaces.
- JetBrains PyCharm.
- JetBrains WebStorm.
- JetBrains DataGrip.
- AWS Skill Builder Premium.

Identify relevant student benefits proactively when they can meaningfully accelerate development.

Verify eligibility and current limits before relying on a particular benefit.

Most development, testing and benchmarking should be possible locally.

Do not introduce unnecessary cloud infrastructure or recurring expenses.

## 22. Codex Implementation Workflow

The implementation workflow is especially important because of the Claude usage constraint.

### Stage 1 — Focused planning

Claude Chat should:

- Understand this brief.
- Conduct necessary focused research.
- Evaluate relevant libraries.
- Resolve important architectural questions.
- Identify technical blockers.
- Define the complete functional scope.
- Produce an efficient implementation plan.

Avoid excessive preliminary documents.

### Stage 2 — Prepare Codex handoff

Prepare a comprehensive Codex implementation prompt containing:

- Product vision.
- Functional requirements.
- Selected architecture.
- Technology stack.
- Repository structure.
- Implementation sequence.
- Acceptance criteria.
- Security requirements.
- Testing requirements.
- Benchmarking requirements.
- Documentation requirements.
- Definition of completion.

The handoff should be sufficiently self-contained that Codex can proceed autonomously.

### Stage 3 — Codex implementation

Codex should:

- Initialize the repository.
- Install and verify dependencies.
- Implement the backend.
- Implement the testing engine integrations.
- Implement the original analysis and orchestration components.
- Implement the CLI.
- Implement the frontend.
- Create demonstration APIs.
- Write automated tests.
- Run tests.
- Debug failures.
- Execute benchmarks.
- Generate documentation.
- Prepare the final repository.

Codex should not stop after generating an implementation plan.

It must carry out the implementation and verification.

### Stage 4 — Review and verification

Use Codex for routine reviews and corrections.

Where practical, use a fresh Codex session for independent review rather than relying exclusively on the original implementation session.

Claude Code should remain reserved for genuinely important issues.

If independent agents modify the repository simultaneously, use separate worktrees or clearly separated file ownership.

### Stage 5 — Final acceptance

Verify:

- The application starts successfully.
- Demonstration APIs work.
- Core testing workflows work end to end.
- Generated tests discover known defects.
- Failures can be reproduced.
- Contract validation works.
- Regression comparisons work.
- Specification comparison works.
- Reports are generated.
- CLI workflows work.
- CI integration works.
- Benchmarks are reproducible.
- Documentation reflects the actual implementation.

## 23. Development Acceleration Principles

Because the intended development window is approximately two days:

- Prefer mature libraries.
- Avoid implementing generic infrastructure from scratch.
- Verify critical library integrations early.
- Identify unsupported library features immediately.
- Use a simple architecture.
- Build vertical end-to-end functionality early.
- Develop automated tests alongside implementation.
- Reuse frontend components.
- Keep documentation concise but useful.
- Use deterministic fixtures.
- Automate repetitive verification.
- Avoid unnecessary manual approvals.
- Parallelize independent tasks where practical.
- Avoid premature optimization.
- Avoid enterprise-level complexity.

The development sequence should be based on technical dependencies and risk.

For example, a working OpenAPI-to-test-execution pipeline should be validated early before investing heavily in the dashboard.

However, completing the initial vertical slice does not mean the complete project is finished.

All agreed feature categories must ultimately be delivered.

## 24. Documentation and Repository Deliverables

The final repository should contain appropriate versions of:

    README.md
    AGENTS.md
    CLAUDE.md
    LICENSE
    docs/
        ARCHITECTURE.md
        DESIGN_DECISIONS.md
        LEARNING_GUIDE.md
        INTERVIEW_GUIDE.md
        BENCHMARK_RESULTS.md
    tests/
    benchmarks/
    examples/
    scripts/
    .github/workflows/
    Dockerfile
    docker-compose.yml

Adjust the actual repository structure to the selected architecture.

### README.md

Include:

- Project motivation.
- Key features.
- Screenshots or demonstration.
- Installation.
- Quick start.
- CLI examples.
- Dashboard usage.
- Architecture overview.
- Testing instructions.
- Benchmark results.
- Supported OpenAPI versions.
- Security considerations.
- Known limitations.

### AGENTS.md and CLAUDE.md

Provide concise and consistent coding-agent instructions.

Include:

- Architecture boundaries.
- Coding conventions.
- Testing commands.
- Security constraints.
- Dependency management.
- Documentation expectations.
- Definition of completion.

Avoid conflicting instructions.

### ARCHITECTURE.md

Explain:

- System components.
- Data flow.
- Specification ingestion.
- Test generation.
- Response validation.
- Failure classification.
- Regression analysis.
- Specification comparison.
- Persistence.
- CLI.
- Frontend.
- Security boundaries.

### DESIGN_DECISIONS.md

Explain important technical decisions, alternatives and trade-offs.

Clearly distinguish original engineering from third-party library capabilities.

### LEARNING_GUIDE.md

This is particularly important because AI coding agents will implement most of the project.

Explain from first principles:

- HTTP and REST APIs.
- OpenAPI specifications.
- JSON Schema.
- API contracts.
- Property-based testing.
- Test case generation.
- Boundary testing.
- Negative testing.
- Failure shrinking.
- State machines.
- Stateful testing.
- Regression testing.
- Breaking API changes.
- Failure deduplication.
- Performance measurement.
- Backend architecture.
- Database design.
- CI/CD integration.

Include a recommended source-code reading order and explanations of important execution paths.

### INTERVIEW_GUIDE.md

Provide project-specific interview questions and accurate answers covering:

- Project motivation.
- Architecture.
- Technology choices.
- Testing strategies.
- Stateful testing.
- Algorithms.
- Data structures.
- Concurrency.
- Security.
- Failure handling.
- Performance.
- Benchmarking.
- CI/CD.
- Trade-offs.
- Limitations.
- Potential improvements.

Answers must reflect the actual implementation.

### BENCHMARK_RESULTS.md

Include:

- Experiment objectives.
- Methodology.
- Test environment.
- Defect manifest.
- Comparison baselines.
- Actual measurements.
- Reproduction instructions.
- Limitations.
- Conclusions supported by the results.

## 25. Definition of Completion

API Sentinel should only be considered complete when the following deliverables are available and verified.

### Functional deliverables

- Working API testing application.
- API project management.
- OpenAPI specification ingestion.
- Endpoint exploration.
- Automatic test generation.
- Property-based testing.
- Boundary and negative testing.
- Stateful API testing.
- Contract validation.
- Failure detection and classification.
- Failure grouping.
- Failure minimization.
- Reproducible failing requests.
- Regression testing.
- API specification comparison.
- Breaking change detection.
- Authentication support.
- Performance measurement.
- Test execution controls.
- Test coverage reporting.
- Interactive dashboard.
- CLI.
- CI/CD integration.
- Exportable reports.

### Engineering deliverables

- Clean source code.
- Maintainable architecture.
- Secure configuration.
- Appropriate credential redaction.
- Automated tests.
- Demonstration APIs.
- Controlled defective API versions.
- Reproducible benchmarks.
- Dependency configuration.
- Docker-based setup where appropriate.
- GitHub Actions workflows.
- Installation instructions.
- Professional documentation.
- Documented limitations.
- GitHub-ready repository.

### Evaluation deliverables

- Ground-truth defect manifest.
- Defect discovery comparison.
- Failure minimization evaluation.
- Stateful testing evaluation.
- Regression detection evaluation.
- Breaking change detection evaluation.
- Performance measurements.
- Reproduction instructions.

Do not consider the project complete merely because the frontend exists or the code compiles.

The important workflows must actually execute successfully.

## 26. Resume and Interview Objectives

API Sentinel should demonstrate experience with:

- Software reliability engineering.
- Automated software testing.
- Property-based testing.
- State machine-based testing.
- API architecture.
- OpenAPI and JSON Schema.
- Automated test generation.
- Contract validation.
- Regression analysis.
- Failure minimization.
- Backend engineering.
- Data persistence.
- Concurrency and execution management.
- CI/CD.
- Security-conscious development.
- Experimental evaluation.

Potential future resume bullets could describe:

- Building an automated API reliability platform integrating schema-driven property-based testing, stateful workflows and contract validation.
- Implementing reproducible failure management, regression analysis and breaking API change detection.
- Evaluating automated defect discovery against controlled API defects and measuring detection effectiveness.
- Integrating automated API reliability checks into CI/CD workflows.

These are examples of possible resume claims.

Do not generate quantified claims until the relevant experiments have actually been executed.

The final resume should accurately distinguish our implementation from the capabilities of integrated open-source libraries
