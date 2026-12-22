GRANT USAGE ON SCHEMA public TO commission_app;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO commission_app;
GRANT INSERT, UPDATE ON users, orders, wallets, platform_wallets,
  payout_accounts, withdrawals, payment_inbox, worker_health,
  reconciliation_cases TO commission_app;
GRANT INSERT ON commission_logs, platform_commission_logs,
  wallet_movements, payment_events, refunds, withdrawal_actions, reconciliation_claims,
  withdrawal_evidence, refund_resolutions, payout_destination_access TO commission_app;
GRANT INSERT, UPDATE, DELETE ON web_login_tickets, auth_rate_limits TO commission_app;
GRANT INSERT ON operator_audit, payout_reviews TO commission_app;
GRANT INSERT, UPDATE ON admin_counters, transfer_jobs, checkout_intents TO commission_app;
GRANT SELECT, UPDATE ON payout_gate TO commission_app;
GRANT INSERT ON payout_instructions, channel_times, bill_reports, bill_reviews TO commission_app;
