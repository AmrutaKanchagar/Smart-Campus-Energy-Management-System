USE smart_campus_energy;

CREATE TABLE IF NOT EXISTS source_monthly_records (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    import_batch_id BIGINT UNSIGNED NOT NULL,
    source_reference VARCHAR(512) NOT NULL,
    period_start DATE NULL,
    period_end DATE NULL,
    month_label VARCHAR(50) NULL,
    evidence_status VARCHAR(30) NOT NULL,
    validation_status VARCHAR(20) NOT NULL,
    exploratory_training_status VARCHAR(20) NOT NULL DEFAULT 'excluded',
    missing_fields JSON NULL,
    original_row_json JSON NULL,
    formula_values_json JSON NULL,
    calculated_values_json JSON NULL,
    validation_details_json JSON NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uq_source_monthly_batch_reference
        (import_batch_id, source_reference(250)),
    KEY idx_source_monthly_period (period_start, period_end),
    KEY idx_source_monthly_evidence (evidence_status),
    CONSTRAINT fk_source_monthly_import_batch
        FOREIGN KEY (import_batch_id)
        REFERENCES import_batches(id)
        ON DELETE RESTRICT
) ENGINE=InnoDB
  DEFAULT CHARSET=utf8mb4
  COLLATE=utf8mb4_0900_ai_ci;

INSERT INTO schema_migrations (migration_id, description)
VALUES (
    '002_source_monthly_records',
    'Preserve original monthly source rows, formulas, calculated values and validation evidence'
)
ON DUPLICATE KEY UPDATE migration_id = VALUES(migration_id);
