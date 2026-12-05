--
-- PostgreSQL database dump
--

\restrict mjdioF3aleLEZ6lQYeL6B5lO7St3uraG5b58WedEsaEQ5TZioXVFjObr4POkpmT

-- Dumped from database version 17.12 (Debian 17.12-1.pgdg13+1)
-- Dumped by pg_dump version 17.12 (Debian 17.12-1.pgdg13+1)

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET transaction_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: nuq; Type: SCHEMA; Schema: -; Owner: postgres
--

CREATE SCHEMA nuq;


ALTER SCHEMA nuq OWNER TO postgres;

--
-- Name: group_status; Type: TYPE; Schema: nuq; Owner: postgres
--

CREATE TYPE nuq.group_status AS ENUM (
    'active',
    'completed',
    'cancelled'
);


ALTER TYPE nuq.group_status OWNER TO postgres;

--
-- Name: job_status; Type: TYPE; Schema: nuq; Owner: postgres
--

CREATE TYPE nuq.job_status AS ENUM (
    'queued',
    'active',
    'completed',
    'failed'
);


ALTER TYPE nuq.job_status OWNER TO postgres;

SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: group_crawl; Type: TABLE; Schema: nuq; Owner: postgres
--

CREATE TABLE nuq.group_crawl (
    id uuid NOT NULL,
    status nuq.group_status DEFAULT 'active'::nuq.group_status NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    owner_id uuid NOT NULL,
    ttl bigint DEFAULT 86400000 NOT NULL,
    expires_at timestamp with time zone
);


ALTER TABLE nuq.group_crawl OWNER TO postgres;

--
-- Name: queue_crawl_finished; Type: TABLE; Schema: nuq; Owner: postgres
--

CREATE TABLE nuq.queue_crawl_finished (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    status nuq.job_status DEFAULT 'queued'::nuq.job_status NOT NULL,
    data jsonb,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    priority integer DEFAULT 0 NOT NULL,
    lock uuid,
    locked_at timestamp with time zone,
    stalls integer,
    finished_at timestamp with time zone,
    listen_channel_id text,
    returnvalue jsonb,
    failedreason text,
    owner_id uuid,
    group_id uuid
)
WITH (autovacuum_vacuum_scale_factor='0.01', autovacuum_analyze_scale_factor='0.01', autovacuum_vacuum_cost_limit='10000', autovacuum_vacuum_cost_delay='0');


ALTER TABLE nuq.queue_crawl_finished OWNER TO postgres;

--
-- Name: queue_scrape; Type: TABLE; Schema: nuq; Owner: postgres
--

CREATE TABLE nuq.queue_scrape (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    status nuq.job_status DEFAULT 'queued'::nuq.job_status NOT NULL,
    data jsonb,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    priority integer DEFAULT 0 NOT NULL,
    lock uuid,
    locked_at timestamp with time zone,
    stalls integer,
    finished_at timestamp with time zone,
    listen_channel_id text,
    returnvalue jsonb,
    failedreason text,
    owner_id uuid,
    group_id uuid
)
WITH (autovacuum_vacuum_scale_factor='0.01', autovacuum_analyze_scale_factor='0.01', autovacuum_vacuum_cost_limit='10000', autovacuum_vacuum_cost_delay='0');


ALTER TABLE nuq.queue_scrape OWNER TO postgres;

--
-- Name: queue_scrape_backlog; Type: TABLE; Schema: nuq; Owner: postgres
--

CREATE TABLE nuq.queue_scrape_backlog (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    data jsonb,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    priority integer DEFAULT 0 NOT NULL,
    listen_channel_id text,
    owner_id uuid,
    group_id uuid,
    times_out_at timestamp with time zone
);


ALTER TABLE nuq.queue_scrape_backlog OWNER TO postgres;

--
-- Name: group_crawl group_crawl_pkey; Type: CONSTRAINT; Schema: nuq; Owner: postgres
--

ALTER TABLE ONLY nuq.group_crawl
    ADD CONSTRAINT group_crawl_pkey PRIMARY KEY (id);


--
-- Name: queue_crawl_finished queue_crawl_finished_pkey; Type: CONSTRAINT; Schema: nuq; Owner: postgres
--

ALTER TABLE ONLY nuq.queue_crawl_finished
    ADD CONSTRAINT queue_crawl_finished_pkey PRIMARY KEY (id);


--
-- Name: queue_scrape_backlog queue_scrape_backlog_pkey; Type: CONSTRAINT; Schema: nuq; Owner: postgres
--

ALTER TABLE ONLY nuq.queue_scrape_backlog
    ADD CONSTRAINT queue_scrape_backlog_pkey PRIMARY KEY (id);


--
-- Name: queue_scrape queue_scrape_pkey; Type: CONSTRAINT; Schema: nuq; Owner: postgres
--

ALTER TABLE ONLY nuq.queue_scrape
    ADD CONSTRAINT queue_scrape_pkey PRIMARY KEY (id);


--
-- Name: idx_group_crawl_status; Type: INDEX; Schema: nuq; Owner: postgres
--

CREATE INDEX idx_group_crawl_status ON nuq.group_crawl USING btree (status) WHERE (status = 'active'::nuq.group_status);


--
-- Name: idx_queue_scrape_backlog_group_id; Type: INDEX; Schema: nuq; Owner: postgres
--

CREATE INDEX idx_queue_scrape_backlog_group_id ON nuq.queue_scrape_backlog USING btree (group_id);


--
-- Name: idx_queue_scrape_group_status; Type: INDEX; Schema: nuq; Owner: postgres
--

CREATE INDEX idx_queue_scrape_group_status ON nuq.queue_scrape USING btree (group_id, status) WHERE (status = ANY (ARRAY['active'::nuq.job_status, 'queued'::nuq.job_status]));


--
-- Name: nuq_group_crawl_completed_expires_at_idx; Type: INDEX; Schema: nuq; Owner: postgres
--

CREATE INDEX nuq_group_crawl_completed_expires_at_idx ON nuq.group_crawl USING btree (expires_at) WHERE (status = 'completed'::nuq.group_status);


--
-- Name: nuq_queue_crawl_finished_completed_created_at_idx; Type: INDEX; Schema: nuq; Owner: postgres
--

CREATE INDEX nuq_queue_crawl_finished_completed_created_at_idx ON nuq.queue_crawl_finished USING btree (created_at) WHERE (status = 'completed'::nuq.job_status);


--
-- Name: nuq_queue_crawl_finished_completed_standalone_created_at_idx; Type: INDEX; Schema: nuq; Owner: postgres
--

CREATE INDEX nuq_queue_crawl_finished_completed_standalone_created_at_idx ON nuq.queue_crawl_finished USING btree (created_at) WHERE ((status = 'completed'::nuq.job_status) AND (group_id IS NULL));


--
-- Name: nuq_queue_crawl_finished_failed_created_at_idx; Type: INDEX; Schema: nuq; Owner: postgres
--

CREATE INDEX nuq_queue_crawl_finished_failed_created_at_idx ON nuq.queue_crawl_finished USING btree (created_at) WHERE (status = 'failed'::nuq.job_status);


--
-- Name: nuq_queue_crawl_finished_failed_standalone_created_at_idx; Type: INDEX; Schema: nuq; Owner: postgres
--

CREATE INDEX nuq_queue_crawl_finished_failed_standalone_created_at_idx ON nuq.queue_crawl_finished USING btree (created_at) WHERE ((status = 'failed'::nuq.job_status) AND (group_id IS NULL));


--
-- Name: nuq_queue_crawl_finished_group_id_idx; Type: INDEX; Schema: nuq; Owner: postgres
--

CREATE INDEX nuq_queue_crawl_finished_group_id_idx ON nuq.queue_crawl_finished USING btree (group_id) WHERE (group_id IS NOT NULL);


--
-- Name: nuq_queue_crawl_finished_queued_optimal_2_idx; Type: INDEX; Schema: nuq; Owner: postgres
--

CREATE INDEX nuq_queue_crawl_finished_queued_optimal_2_idx ON nuq.queue_crawl_finished USING btree (priority, created_at, id) WHERE (status = 'queued'::nuq.job_status);


--
-- Name: nuq_queue_scrape_backlog_group_mode_idx; Type: INDEX; Schema: nuq; Owner: postgres
--

CREATE INDEX nuq_queue_scrape_backlog_group_mode_idx ON nuq.queue_scrape_backlog USING btree (group_id) WHERE ((data ->> 'mode'::text) = 'single_urls'::text);


--
-- Name: nuq_queue_scrape_backlog_owner_id_idx; Type: INDEX; Schema: nuq; Owner: postgres
--

CREATE INDEX nuq_queue_scrape_backlog_owner_id_idx ON nuq.queue_scrape_backlog USING btree (owner_id);


--
-- Name: nuq_queue_scrape_backlog_times_out_at_idx; Type: INDEX; Schema: nuq; Owner: postgres
--

CREATE INDEX nuq_queue_scrape_backlog_times_out_at_idx ON nuq.queue_scrape_backlog USING btree (times_out_at);


--
-- Name: nuq_queue_scrape_completed_standalone_created_at_idx; Type: INDEX; Schema: nuq; Owner: postgres
--

CREATE INDEX nuq_queue_scrape_completed_standalone_created_at_idx ON nuq.queue_scrape USING btree (created_at) WHERE ((status = 'completed'::nuq.job_status) AND (group_id IS NULL));


--
-- Name: nuq_queue_scrape_failed_created_at_idx; Type: INDEX; Schema: nuq; Owner: postgres
--

CREATE INDEX nuq_queue_scrape_failed_created_at_idx ON nuq.queue_scrape USING btree (created_at) WHERE (status = 'failed'::nuq.job_status);


--
-- Name: nuq_queue_scrape_failed_standalone_created_at_idx; Type: INDEX; Schema: nuq; Owner: postgres
--

CREATE INDEX nuq_queue_scrape_failed_standalone_created_at_idx ON nuq.queue_scrape USING btree (created_at) WHERE ((status = 'failed'::nuq.job_status) AND (group_id IS NULL));


--
-- Name: nuq_queue_scrape_group_completed_listing_idx; Type: INDEX; Schema: nuq; Owner: postgres
--

CREATE INDEX nuq_queue_scrape_group_completed_listing_idx ON nuq.queue_scrape USING btree (group_id, finished_at, created_at) WHERE ((status = 'completed'::nuq.job_status) AND ((data ->> 'mode'::text) = 'single_urls'::text));


--
-- Name: nuq_queue_scrape_group_failed_listing_idx; Type: INDEX; Schema: nuq; Owner: postgres
--

CREATE INDEX nuq_queue_scrape_group_failed_listing_idx ON nuq.queue_scrape USING btree (group_id, id) WHERE ((status = 'failed'::nuq.job_status) AND ((data ->> 'mode'::text) = 'single_urls'::text));


--
-- Name: nuq_queue_scrape_group_id_idx; Type: INDEX; Schema: nuq; Owner: postgres
--

CREATE INDEX nuq_queue_scrape_group_id_idx ON nuq.queue_scrape USING btree (group_id) WHERE (group_id IS NOT NULL);


--
-- Name: nuq_queue_scrape_group_mode_status_idx; Type: INDEX; Schema: nuq; Owner: postgres
--

CREATE INDEX nuq_queue_scrape_group_mode_status_idx ON nuq.queue_scrape USING btree (group_id, status) WHERE ((data ->> 'mode'::text) = 'single_urls'::text);


--
-- Name: nuq_queue_scrape_group_owner_mode_idx; Type: INDEX; Schema: nuq; Owner: postgres
--

CREATE INDEX nuq_queue_scrape_group_owner_mode_idx ON nuq.queue_scrape USING btree (group_id, owner_id) WHERE ((data ->> 'mode'::text) = 'single_urls'::text);


--
-- Name: nuq_queue_scrape_queued_optimal_2_idx; Type: INDEX; Schema: nuq; Owner: postgres
--

CREATE INDEX nuq_queue_scrape_queued_optimal_2_idx ON nuq.queue_scrape USING btree (priority, created_at, id) WHERE (status = 'queued'::nuq.job_status);


--
-- Name: queue_crawl_finished_active_locked_at_idx; Type: INDEX; Schema: nuq; Owner: postgres
--

CREATE INDEX queue_crawl_finished_active_locked_at_idx ON nuq.queue_crawl_finished USING btree (locked_at) WHERE (status = 'active'::nuq.job_status);


--
-- Name: queue_scrape_active_locked_at_idx; Type: INDEX; Schema: nuq; Owner: postgres
--

CREATE INDEX queue_scrape_active_locked_at_idx ON nuq.queue_scrape USING btree (locked_at) WHERE (status = 'active'::nuq.job_status);


--
-- PostgreSQL database dump complete
--

\unrestrict mjdioF3aleLEZ6lQYeL6B5lO7St3uraG5b58WedEsaEQ5TZioXVFjObr4POkpmT

