from src.control_plane.budget import Account, BudgetLedger, JobUsage, RateCard


def test_job_usage_separates_settled_spend_from_uncertain_holds(tmp_path):
    ledger = BudgetLedger(str(tmp_path / "ledger.sqlite3"))
    rates = RateCard("openai", "synthetic", "test", 1, 5)  # a hold of 100 in, 20 out is 200
    job, other = Account("t", "a" * 32, "run"), Account("t", "b" * 32, "run")
    for account in (job, other):
        ledger.configure(account, job_cap=10_000, run_cap=50_000)

    answered = ledger.reserve(job, rates, 100, 20)
    ledger.mark_sent(answered)
    ledger.settle(answered, input_tokens=40, output_tokens=6)  # 40 + 30 = 70
    lost = ledger.reserve(job, rates, 100, 20)
    ledger.mark_sent(lost)  # sent, never answered: still held
    unsent = ledger.reserve(job, rates, 100, 20)
    ledger.release(unsent)  # never sent: costs nothing
    ledger.reserve(other, rates, 100, 20)  # another job's hold is not this job's

    assert ledger.job_usage(job) == JobUsage(
        settled_microusd=70,
        uncertain_microusd=200,
        input_tokens=40,
        output_tokens=6,
        requests=2,
    )
    assert ledger.job_usage(Account("t", "c" * 32, "run")) == JobUsage(0, 0, 0, 0, 0)
