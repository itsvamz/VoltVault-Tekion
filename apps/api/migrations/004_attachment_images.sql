CREATE TABLE IF NOT EXISTS attachment_images (
    dealer VARCHAR(40) NOT NULL,
    id VARCHAR(64) NOT NULL,
    jpeg BYTEA NOT NULL,
    PRIMARY KEY (dealer, id)
);
