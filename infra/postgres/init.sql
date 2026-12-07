-- Local development only: one PostgreSQL server, one database + user per service
-- (database-per-service). In production use separate managed databases (e.g. RDS).
CREATE USER posts WITH PASSWORD 'posts-local';
CREATE DATABASE posts OWNER posts;

CREATE USER media WITH PASSWORD 'media-local';
CREATE DATABASE media OWNER media;
