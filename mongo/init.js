// MongoDB initialisation script — runs once on first container start.
// Creates indexes used by the scraper application.

db = db.getSiblingDB("scraper");

db.createCollection("jobs");
db.createCollection("results");

db.jobs.createIndex({ job_id: 1 }, { unique: true });
db.jobs.createIndex({ created_at: -1 });
db.jobs.createIndex({ status: 1 });

db.results.createIndex({ job_id: 1 });
db.results.createIndex({ url: 1 });
db.results.createIndex({ job_id: 1, url: 1 });

print("scraper DB initialised");
