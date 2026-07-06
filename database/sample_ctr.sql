CREATE TABLE IF NOT EXISTS campaigns (
    campaign_id SERIAL PRIMARY KEY,
    campaign_name TEXT NOT NULL,
    channel TEXT NOT NULL,
    start_date DATE NOT NULL,
    end_date DATE NOT NULL,
    budget NUMERIC(12, 2) NOT NULL
);

CREATE TABLE IF NOT EXISTS daily_performance (
    performance_id SERIAL PRIMARY KEY,
    campaign_id INTEGER NOT NULL REFERENCES campaigns(campaign_id),
    performance_date DATE NOT NULL,
    impressions INTEGER NOT NULL,
    clicks INTEGER NOT NULL,
    conversions INTEGER NOT NULL,
    spend NUMERIC(12, 2) NOT NULL
);

INSERT INTO campaigns (campaign_name, channel, start_date, end_date, budget)
VALUES
    ('Spring Launch', 'Search', '2026-01-01', '2026-03-31', 25000.00),
    ('Summer Push', 'Social', '2026-04-01', '2026-06-30', 18000.00)
ON CONFLICT DO NOTHING;

INSERT INTO daily_performance (
    campaign_id,
    performance_date,
    impressions,
    clicks,
    conversions,
    spend
)
VALUES
    (1, '2026-01-05', 12000, 480, 36, 650.00),
    (1, '2026-01-06', 13500, 540, 42, 710.00),
    (2, '2026-04-05', 9800, 360, 28, 520.00),
    (2, '2026-04-06', 10400, 390, 31, 560.00)
ON CONFLICT DO NOTHING;

