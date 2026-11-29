CREATE USER gitea WITH PASSWORD 'giteapass';
CREATE DATABASE gitea OWNER gitea;
CREATE USER redmine WITH PASSWORD 'redminepass';
CREATE DATABASE redmine OWNER redmine;

-- Our index (D-29). pgvector goes into template1, so foo and the test suite's scratch
-- databases (made by foo, which is not a superuser) have it.
\connect template1
CREATE EXTENSION vector;
\connect mattermost
CREATE USER foo WITH PASSWORD 'foopass' CREATEDB;
CREATE DATABASE foo OWNER foo;
