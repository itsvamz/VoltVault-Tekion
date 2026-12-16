"""One adapter per training source. Each module has:

SOURCE      what ml.source records (id, name, url, licence, allowed_use, attribution)
originals() fetches and checks the source's files, returns [(path, name, url), ...]
rows(*paths) returns (table name, [row dict, ...]); pipeline.py validates them (rows.py)
"""
