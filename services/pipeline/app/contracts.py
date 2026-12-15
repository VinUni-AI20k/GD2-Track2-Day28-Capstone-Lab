"""Shared SQL contract evaluation; storage and approval guards belong to each flow."""
import hashlib

import yaml


def evaluate(path, connection):
    content = path.read_bytes()
    definition = yaml.safe_load(content)
    checks, failed = [], []
    for dataset in definition['datasets']:
        for check in dataset['checks']:
            # SQL errors propagate: an unevaluated check cannot pass.
            count = int(connection.execute(check['sql']).fetchone()[0])
            result = {'name': check['name'], 'description': check['description'], 'count': count}
            checks.append(result)
            if count:
                result['keys'] = [str(row[0]) for row in connection.execute(check['keys_sql']).fetchmany(20)]
                failed.append(result)
    return hashlib.sha256(content).hexdigest(), checks, failed
