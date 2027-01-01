#!/bin/bash
# DB를 처음 만들 때 한 번 돈다. 역할과 DB를 만들고, 표는 웹이 켜지면서 만든다. ops/pg-init.ps1과 같은 일을 한다.
set -euo pipefail
psql -v ON_ERROR_STOP=1 -v password="$POSTGRES_PASSWORD" -U postgres -d postgres <<'SQL'
CREATE ROLE arbiter_owner LOGIN PASSWORD :'password';
CREATE ROLE arbiter_web LOGIN PASSWORD :'password';
CREATE ROLE arbiter_worker LOGIN PASSWORD :'password';
CREATE DATABASE arbiter OWNER arbiter_owner;
CREATE DATABASE arbiter_test OWNER arbiter_owner;
SQL
