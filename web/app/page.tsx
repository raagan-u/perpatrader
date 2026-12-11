const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export default function Home() {
  return (
    <main>
      <section className="eyebrow">PAPER NETWORK</section>
      <h1>Perp Trading Desk</h1>
      <p>
        The workspace is ready. The first vertical slice will connect point-in-time evidence,
        analysis outcomes, approval, the deterministic gate and paper execution.
      </p>
      <dl>
        <div>
          <dt>Execution</dt>
          <dd>Paper · locked</dd>
        </div>
        <div>
          <dt>Model profile</dt>
          <dd>Free</dd>
        </div>
        <div>
          <dt>API</dt>
          <dd>{API_URL}</dd>
        </div>
      </dl>
    </main>
  );
}
