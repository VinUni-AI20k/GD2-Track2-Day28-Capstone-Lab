\getenv dbpass LITELLM_DB_PASSWORD
CREATE ROLE litellm LOGIN PASSWORD :'dbpass';
CREATE DATABASE litellm OWNER litellm;
