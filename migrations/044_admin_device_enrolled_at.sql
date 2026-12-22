-- When each admin's device was enrolled (docs/admin/ADMIN-CENTER.md, "Devices").
--
-- The Devices zone shows it beside the fingerprint. admin.cli sets it on
-- create and enroll-device. Devices enrolled before this column existed were
-- enrolled when their admin was created, so that is the backfill.
ALTER TABLE admins ADD COLUMN device_enrolled_at TIMESTAMP;
UPDATE admins SET device_enrolled_at = created_at
 WHERE device_fingerprint IS NOT NULL AND device_enrolled_at IS NULL;
