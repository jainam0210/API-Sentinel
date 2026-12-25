// Every field help text in the dashboard lives here so it can be edited in one place.
// Each entry says what the field means, the accepted format, a valid example and the default.

// One secret header and one identifier header, as the Header references field accepts them.
export const headerExample = 'X-Service-Key=env:SERVICE_KEY\nX-Tenant-ID=env:TENANT_ID secret:false'

export type FieldHelp = { meaning: string; format: string; example: string; default: string }

const reference = (meaning: string, example: string): FieldHelp => ({
  meaning: `${meaning} Only the reference is stored; the value is read when the run starts.`,
  format: 'env:VARIABLE (a server environment variable) or session:ID (a value held in server memory).',
  example, default: 'None. Required for this authentication type.',
})

export const fieldHelp = {
  // Add target
  targetName: {
    meaning: 'A name for this API instance, shown wherever the target is listed.',
    format: 'Any text.', example: 'Local bookstore', default: 'None. Required.',
  },
  baseUrl: {
    meaning: 'The address every request is sent to. Servers listed in the specification are ignored.',
    format: 'http:// or https:// followed by the host and an optional port and path.',
    example: 'http://127.0.0.1:8081', default: 'None. Required.',
  },
  environment: {
    meaning: 'Where the API runs. Production is limited to GET, HEAD and OPTIONS at up to 2 requests per second unless a run stores an unsafe override.',
    format: 'Local, Test, Staging or Production.', example: 'Local', default: 'Local.',
  },
  authorizedBy: {
    meaning: 'Your name — the person who confirms you may test this API. It is stored with the confirmation time.',
    format: 'A person’s name.', example: 'Priya Shah', default: 'None. Required.',
  },
  allowedMethods: {
    meaning: 'HTTP methods a run may send to this target. Operations using other methods are skipped.',
    format: 'Tick one or more methods.', example: 'GET, HEAD, OPTIONS, POST',
    default: 'Local and Test: all methods except TRACE. Staging and Production: GET, HEAD and OPTIONS.',
  },
  oauthHosts: {
    meaning: 'Extra hosts the OAuth2 client-credentials flow may contact for tokens.',
    format: 'Hostnames separated by commas or spaces.', example: 'auth.example.com', default: 'None.',
  },
  privateNetwork: {
    meaning: 'Lets a non-Local target resolve to private or loopback addresses. Local targets always may.',
    format: 'Checkbox.', example: 'Ticked for a Test server at 10.0.0.12', default: 'Off.',
  },
  authorizationConfirmed: {
    meaning: 'Confirms that the person named above is allowed to test this API. Required each time the target is saved.',
    format: 'Checkbox.', example: 'Ticked', default: 'Off.',
  },

  // Run configuration: target and selection
  runTarget: {
    meaning: 'The saved target this run sends requests to. Its environment and allowed methods apply.',
    format: 'Choose a target saved in Projects.', example: 'Local bookstore · http://127.0.0.1:8081 (local)', default: 'None. Required.',
  },
  includeOperations: {
    meaning: 'Test only these operations.',
    format: 'operationId values separated by commas.', example: 'listBooks, getBook', default: 'Empty: every operation.',
  },
  excludeOperations: {
    meaning: 'Never test these operations, even when they are included otherwise.',
    format: 'operationId values separated by commas.', example: 'deleteBook', default: 'Empty: none excluded.',
  },
  pathGlob: {
    meaning: 'Test only operations whose path template matches this pattern.',
    format: 'A glob where * matches any characters and ? matches one.', example: '/books/*', default: '* (every path).',
  },

  // Run configuration: budgets and limits
  max_examples_per_op: {
    meaning: 'How many generated cases each operation gets per strategy.',
    format: 'Whole number from 1 to 10,000.', example: '50', default: '50.',
  },
  max_requests_total: {
    meaning: 'The run stops after sending this many requests in total.',
    format: 'Whole number from 1 to 1,440,000.', example: '1000', default: '1000.',
  },
  max_run_seconds: {
    meaning: 'The run stops after this many seconds.',
    format: 'Whole number of seconds from 1 to 7200.', example: '300', default: '300.',
  },
  request_timeout_s: {
    meaning: 'How long to wait for each response before counting a timeout.',
    format: 'Seconds above 0, up to 120. Decimals allowed.', example: '10', default: '10.',
  },
  rate_limit_rps: {
    meaning: 'The most requests sent per second across every phase.',
    format: 'Requests per second above 0, up to 200 (2 for Production). Decimals allowed.', example: '20',
    default: 'Local and Test: 20. Staging and Production: 2.',
  },
  concurrency: {
    meaning: 'Parallel requests in performance measurement and regression replay. Other phases run one request at a time.',
    format: 'Whole number from 1 to 32.', example: '4', default: '1.',
  },
  max_request_bytes: {
    meaning: 'Generated requests larger than this are not sent.',
    format: 'Bytes, from 1 to 16,777,216 (16 MiB).', example: '1048576 (1 MiB)', default: '1048576 (1 MiB).',
  },
  max_response_bytes: {
    meaning: 'Responses are read up to this size; larger bodies are cut off and marked.',
    format: 'Bytes, from 1 to 16,777,216 (16 MiB).', example: '1048576 (1 MiB)', default: '1048576 (1 MiB).',
  },
  max_stateful_steps: {
    meaning: 'The longest sequence of linked calls a stateful test makes.',
    format: 'Whole number from 1 to 1000.', example: '10', default: '10.',
  },
  seed: {
    meaning: 'Makes generated cases repeatable: the same seed and settings produce the same cases.',
    format: 'Whole number from 0 to 9,007,199,254,740,991.', example: '42', default: 'Blank: the server picks one and records it.',
  },

  runLabel: {
    meaning: 'A name for this run, shown wherever runs are listed or compared.',
    format: 'Text of up to 200 characters.', example: 'Before the pagination fix', default: 'Empty: the target name and start time are shown.',
  },

  // Run configuration: authentication
  authKind: {
    meaning: 'How requests prove who is calling.',
    format: 'None, Bearer token, API key, Basic, Custom headers or OAuth2 client credentials.', example: 'API key', default: 'None.',
  },
  token: reference('The bearer token sent in the Authorization header.', 'env:CATALOG_TOKEN'),
  key: reference('The API key value.', 'env:BOOK_KEY'),
  username: reference('The Basic authentication user name.', 'env:API_USER'),
  password: reference('The Basic authentication password.', 'env:API_PASSWORD'),
  client_id: reference('The OAuth2 client ID.', 'env:OAUTH_CLIENT_ID'),
  client_secret: reference('The OAuth2 client secret.', 'env:OAUTH_CLIENT_SECRET'),
  keyLocation: {
    meaning: 'Where the API key is placed in each request.',
    format: 'Header, Query or Cookie.', example: 'Header', default: 'The location the specification declares, otherwise Header.',
  },
  keyName: {
    meaning: 'The header, query parameter or cookie name that carries the key. Without it no key is sent.',
    format: 'A name as the API documents it.', example: 'X-API-Key', default: 'The key the specification declares, if any. Required.',
  },
  tokenUrl: {
    meaning: 'The OAuth2 token endpoint. Its host must be the target or listed in the target’s allowed OAuth hosts.',
    format: 'An http:// or https:// URL.', example: 'https://auth.example.com/oauth/token', default: 'None. Required.',
  },
  scopes: {
    meaning: 'OAuth2 scopes requested with the token.',
    format: 'Scope names separated by commas.', example: 'books:read, books:write', default: 'None.',
  },
  headerRefs: {
    meaning: 'Headers added to every request, each with a credential reference. Add secret:false for a value that is not secret, such as a tenant ID, so it stays readable in captures.',
    format: 'One Name=reference per line, optionally followed by secret:false.',
    example: headerExample, default: 'None. Required for this authentication type.',
  },

  // Regressions
  volatileConfigured: {
    meaning: 'Paths you listed as volatile. They are ignored completely, so changes of value, type and presence are all hidden.',
    format: 'JSONPaths or JSON pointers in ignore_volatile, under checks in the baseline run’s configuration.',
    example: '$.items[*].updated_at', default: 'None.',
  },
  volatileDetected: {
    meaning: 'Values that differed between two replays of the baseline. Only value changes are hidden. A change of type or presence is still reported.',
    format: 'Found automatically, in comparisons that replay the requests.',
    example: '/nonce', default: 'None without a replay.',
  },
  volatileHeuristic: {
    meaning: 'Names or values that look like timestamps, UUIDs, identifiers or tokens. This is a guess, so only value changes are hidden. A change of type or presence is still reported.',
    format: 'Found automatically, in every comparison.',
    example: '/items/*/created_at', default: 'Always on.',
  },

  // Settings
  retentionRuns: {
    meaning: 'How many of each project’s newest finished runs keep every case record. Older runs keep summaries, failures and the replay corpus.',
    format: 'Whole number, 1 or more. Counted per project.', example: '20', default: '20.',
  },
  maxConcurrentRuns: {
    meaning: 'How many runs the server executes at the same time. Further runs wait in the queue.',
    format: 'Whole number, 1 or 2.', example: '1', default: '1.',
  },
  serverToken: {
    meaning: 'The server’s API_SENTINEL_TOKEN, needed when the server listens beyond loopback. It is kept in this tab’s memory only.',
    format: 'The token text.', example: 'A long random string set by whoever started the server', default: 'Empty: no token sent.',
  },
} satisfies Record<string, FieldHelp>

export type HelpTopic = keyof typeof fieldHelp
