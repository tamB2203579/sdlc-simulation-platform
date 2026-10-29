declare module "plantuml-encoder" {
  /** Encode PlantUML source into the compressed token used in plantuml server URLs. */
  export function encode(text: string): string;
  export function decode(encoded: string): string;
  const _default: { encode: typeof encode; decode: typeof decode };
  export default _default;
}
