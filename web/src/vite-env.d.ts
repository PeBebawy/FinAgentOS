/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** "1" builds the static public demonstration; absent means the local app. */
  readonly VITE_FAOS_DEMO?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
