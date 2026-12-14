/** TankWise card and its editor. */

import { TankWiseCard } from "./card";
import { TankWiseCardEditor } from "./editor";

const ELEMENTS: Array<[string, CustomElementConstructor]> = [
  ["tankwise-card", TankWiseCard as unknown as CustomElementConstructor],
  ["tankwise-card-editor", TankWiseCardEditor as unknown as CustomElementConstructor],
];

for (const [name, element] of ELEMENTS) {
  if (!customElements.get(name)) customElements.define(name, element);
}

interface CardEntry {
  type: string;
  name: string;
  description: string;
  preview: boolean;
  documentationURL: string;
}

const registry = window as unknown as { customCards?: CardEntry[] };
registry.customCards = registry.customCards || [];
// The card picker reads this once, before any card exists: the language of
// the page (Home Assistant sets it from the user profile) is all there is.
const spanish = (document.documentElement.lang || navigator.language || "")
  .toLowerCase()
  .startsWith("es");
const CARD: CardEntry = {
  type: "tankwise-card",
  name: "TankWise",
  description: spanish
    ? "El termo de un vistazo: agua por capas, litros de ducha, objetivo con boost, citas y calentamiento."
    : "The water heater at a glance: water by layers, shower litres, target with boost, appointments and heating.",
  preview: true,
  documentationURL: "https://github.com/horizonteroot/ha-tankwise",
};
if (!registry.customCards.some((known) => known.type === CARD.type)) {
  registry.customCards.push(CARD);
}
