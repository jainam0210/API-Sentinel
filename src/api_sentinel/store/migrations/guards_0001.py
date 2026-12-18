"""Frozen SQLite JSON1 guards for revision 0001 and metadata-created databases.

Do not rely on connection-local Python functions. Plain sqlite3 clients must
enforce the same reference grammar, including updates of kind alone.
"""

from collections.abc import Iterator

TABLES = ("auth_ref", "run_config", "run")


# GLOB's * matches arbitrary characters, so exclude invalid suffixes separately.
def reference(alias: str) -> str:
    return f"""(
        {alias}.type = 'text' AND (
            (substr({alias}.value,1,4) = 'env:' AND substr({alias}.value,5,1) GLOB '[A-Za-z_]'
              AND substr({alias}.value,5) NOT GLOB '*[^A-Za-z0-9_]*')
            OR (substr({alias}.value,1,8) = 'session:' AND length({alias}.value)>8
              AND substr({alias}.value,9) NOT GLOB '*[^A-Za-z0-9_-]*')
        )
    )"""


def guards(table: str) -> Iterator[str]:
    if table not in TABLES:
        raise ValueError("Unknown table")
    if table == "auth_ref":
        auth = "NEW.config_json"
        match = "OR NEW.kind IS NOT kind"
        run_checks = ""
    else:
        auth = """COALESCE((SELECT value FROM json_each(NEW.config_json)
                    WHERE key='auth'), '{"kind":"none"}')"""
        match = ""
        run_checks = f"""
        SELECT RAISE(ABORT,'invalid run configuration') WHERE
            EXISTS (SELECT 1 FROM json_each(NEW.config_json)
                WHERE key NOT IN ('auth','project_id','spec_version_id','target','selection',
                    'strategies','limits','checks','seed','engine_versions','allow_unsafe_production')
                OR (key IN ('auth','strategies','engine_versions') AND type!='object'));
        SELECT RAISE(ABORT,'credentials forbidden in options') WHERE EXISTS (
            SELECT 1 FROM json_each(NEW.config_json) AS root,
              json_tree(root.value) AS opt
            WHERE root.key IN ('strategies','engine_versions') AND (
                instr(lower(opt.key),'password') OR instr(lower(opt.key),'secret')
                OR instr(lower(opt.key),'token') OR instr(lower(opt.key),'apikey')
                OR instr(lower(opt.key),'api_key') OR instr(lower(opt.key),'api-key')
                OR lower(opt.key) IN ('authorization','cookie','cookies','set-cookie','proxy-authorization')
                OR lower(opt.key) IN (
                    SELECT lower(key) FROM json_each(NEW.config_json,'$.auth.values')
                    WHERE json_extract(NEW.config_json,'$.auth.kind')='headers'
                    UNION SELECT lower(json_extract(NEW.config_json,'$.auth.name'))
                    WHERE json_extract(NEW.config_json,'$.auth.kind')='api_key'
                )
            ) AND NOT {reference("opt")}
        );
        """
    for action in ("INSERT", "UPDATE"):
        yield f"""
        CREATE TRIGGER guard_{table}_{action.lower()} BEFORE {action} ON {table}
        BEGIN
          SELECT RAISE(ABORT,'invalid configuration JSON') WHERE
            typeof(NEW.config_json)!='text' OR NOT json_valid(NEW.config_json)
            OR instr(NEW.config_json,char(0)) OR instr(NEW.config_json,'\\u0000');
          SELECT RAISE(ABORT,'invalid configuration object') WHERE
            json_type(NEW.config_json)!='object' OR EXISTS (
                SELECT 1 FROM json_tree(NEW.config_json)
                GROUP BY parent,key HAVING count(*)>1
            );
          {run_checks}
          SELECT RAISE(ABORT,'invalid auth configuration') FROM (
            SELECT auth,json_extract(auth,'$.kind') AS kind,
              json_extract(auth,'$.location') AS location,
              json_extract(auth,'$.name') AS name,
              json_extract(auth,'$.token_url') AS url
            FROM (SELECT {auth} AS auth)
          ) WHERE kind IS NULL OR kind NOT IN ('none','bearer','api_key','basic','headers','oauth2_cc')
            {match}
            OR EXISTS (SELECT 1 FROM json_each(auth) WHERE
                key NOT IN ('kind','values','location','name','token_url','scopes')
                OR (key='values' AND type!='object')
                OR (key='scopes' AND type!='array')
                OR (key IN ('name','location','token_url') AND type NOT IN ('null','text')))
            OR (kind!='none' AND NOT EXISTS (SELECT 1 FROM json_each(auth,'$.values')))
            OR EXISTS (SELECT 1 FROM json_each(auth,'$.values') AS credential WHERE NOT {reference("credential")})
            OR EXISTS (SELECT 1 FROM json_each(auth,'$.scopes') WHERE type!='text')
            OR (location IS NOT NULL AND location NOT IN ('header','query','cookie'))
            OR (kind='api_key' AND (location IS NULL OR coalesce(length(name),0)=0))
            OR (kind='oauth2_cc' AND url IS NULL)
            OR (url IS NOT NULL AND (
                (lower(url) NOT GLOB 'https://?*' AND lower(url) NOT GLOB 'http://?*')
                OR substr(url,instr(url,'://')+3,1) IN ('/',':')
                OR url GLOB '*[@?# ]*' OR instr(url,char(10)) OR instr(url,char(13))
            ));
        END
        """
