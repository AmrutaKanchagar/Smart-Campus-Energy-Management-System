-- Migration 001: Phase 2 data foundation
-- MySQL 8.0+
-- Creates metadata and monthly-data storage without modifying existing tables.
-- No source workbook data is imported by this migration.

USE smart_campus_energy;

-- 1. Migration history
CREATE TABLE IF NOT EXISTS schema_migrations (
    migration_id VARCHAR(100) PRIMARY KEY,
    description VARCHAR(255) NOT NULL,
    applied_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

-- 2. Unique source-workbook versions, identified by SHA-256
CREATE TABLE IF NOT EXISTS data_sources (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    source_filename VARCHAR(255) NOT NULL,
    source_path TEXT NULL,
    source_sha256 CHAR(64) NOT NULL,
    source_format VARCHAR(20) NOT NULL,
    source_sheet VARCHAR(100) NULL,
    parser_metadata JSON NULL,
    first_seen_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_data_sources_sha256 (source_sha256)
) ENGINE=InnoDB;

-- 3. Each import or dry-run attempt against a source version
CREATE TABLE IF NOT EXISTS import_batches (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    data_source_id BIGINT UNSIGNED NOT NULL,
    idempotency_key VARCHAR(150) NOT NULL,
    batch_status VARCHAR(30) NOT NULL DEFAULT 'created',
    import_mode VARCHAR(30) NOT NULL DEFAULT 'dry_run',
    total_records INT UNSIGNED NOT NULL DEFAULT 0,
    accepted_records INT UNSIGNED NOT NULL DEFAULT 0,
    review_records INT UNSIGNED NOT NULL DEFAULT 0,
    rejected_records INT UNSIGNED NOT NULL DEFAULT 0,
    estimated_records INT UNSIGNED NOT NULL DEFAULT 0,
    started_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at TIMESTAMP NULL,
    summary JSON NULL,
    CONSTRAINT fk_import_batches_source
        FOREIGN KEY (data_source_id) REFERENCES data_sources(id),
    UNIQUE KEY uq_import_batch_idempotency
        (data_source_id, idempotency_key),
    KEY idx_import_batches_status (batch_status),
    CONSTRAINT chk_import_batch_mode
        CHECK (import_mode IN ('dry_run', 'approved_import')),
    CONSTRAINT chk_import_batch_status
        CHECK (batch_status IN (
            'created', 'validating', 'previewed',
            'approved', 'completed', 'failed', 'cancelled'
        ))
) ENGINE=InnoDB;

-- 4. Monthly campus energy values.
-- These are reported monthly channels, not assumed physical meter registers.
CREATE TABLE IF NOT EXISTS monthly_energy_records (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    import_batch_id BIGINT UNSIGNED NOT NULL,
    source_reference VARCHAR(512) NOT NULL,
    period_start DATE NULL,
    period_end DATE NULL,
    channel VARCHAR(40) NOT NULL,
    value DECIMAL(18,4) NULL,
    unit VARCHAR(30) NOT NULL DEFAULT 'kWh',
    evidence_status VARCHAR(30) NOT NULL,
    validation_status VARCHAR(20) NOT NULL,
    exploratory_training_status VARCHAR(20) NOT NULL DEFAULT 'excluded',
    eligible_for_database BOOLEAN NOT NULL DEFAULT FALSE,
    original_values JSON NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_monthly_energy_batch
        FOREIGN KEY (import_batch_id) REFERENCES import_batches(id),
    UNIQUE KEY uq_monthly_energy_source_channel
        (import_batch_id, source_reference(250), channel),
    KEY idx_monthly_energy_period (period_start, period_end),
    KEY idx_monthly_energy_channel (channel),
    KEY idx_monthly_energy_evidence (evidence_status),
    CONSTRAINT chk_monthly_energy_channel
        CHECK (channel IN (
            'import', 'export', 'net_consumption', 'solar_generation'
        )),
    CONSTRAINT chk_monthly_energy_evidence
        CHECK (evidence_status IN (
            'verified_actual', 'unverified_actual',
            'estimated', 'missing', 'rejected'
        )),
    CONSTRAINT chk_monthly_energy_validation
        CHECK (validation_status IN ('valid', 'review', 'rejected')),
    CONSTRAINT chk_monthly_energy_training
        CHECK (exploratory_training_status IN ('eligible', 'excluded'))
) ENGINE=InnoDB;

-- 5. Preserve validator findings against their original source records.
CREATE TABLE IF NOT EXISTS data_quality_findings (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    import_batch_id BIGINT UNSIGNED NOT NULL,
    source_reference VARCHAR(512) NULL,
    finding_code VARCHAR(100) NOT NULL,
    severity VARCHAR(20) NOT NULL,
    message TEXT NOT NULL,
    affected_fields JSON NULL,
    finding_values JSON NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_quality_findings_batch
        FOREIGN KEY (import_batch_id) REFERENCES import_batches(id),
    KEY idx_quality_findings_code (finding_code),
    KEY idx_quality_findings_severity (severity),
    KEY idx_quality_findings_source (source_reference(250)),
    CONSTRAINT chk_quality_finding_severity
        CHECK (severity IN ('info', 'warning', 'error'))
) ENGINE=InnoDB;

-- 6. Keep the college cross-check attestation separate from bill verification.
-- Reviewer and attestation date remain nullable until actually established.
CREATE TABLE IF NOT EXISTS verification_attestations (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    import_batch_id BIGINT UNSIGNED NOT NULL,
    attestation_type VARCHAR(50) NOT NULL,
    attestation_status VARCHAR(30) NOT NULL DEFAULT 'recorded',
    evidence_basis TEXT NOT NULL,
    reviewer_name VARCHAR(150) NULL,
    attested_at DATETIME NULL,
    notes TEXT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_attestations_batch
        FOREIGN KEY (import_batch_id) REFERENCES import_batches(id),
    KEY idx_attestations_type (attestation_type),
    CONSTRAINT chk_attestation_type
        CHECK (attestation_type IN (
            'college_record_cross_check',
            'original_bill_verification',
            'other'
        )),
    CONSTRAINT chk_attestation_status
        CHECK (attestation_status IN (
            'recorded', 'pending_review', 'confirmed', 'withdrawn'
        ))
) ENGINE=InnoDB;

-- Record this migration only after all statements above succeed.
INSERT INTO schema_migrations (migration_id, description)
VALUES (
    '001_phase2_data_foundation',
    'Create source tracking, import batches, monthly energy records, data-quality findings and verification attestations'
)
ON DUPLICATE KEY UPDATE migration_id = VALUES(migration_id);
