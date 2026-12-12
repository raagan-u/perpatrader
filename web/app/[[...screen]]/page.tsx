import { TradingDesk } from "../trading-desk";

const screens = ["run", "desk", "history", "copilot", "states"];

export function generateStaticParams() {
  return [{ screen: [] }, ...screens.map((screen) => ({ screen: [screen] }))];
}

export default function Home() {
  return <TradingDesk />;
}
