const nextJest = require("next/jest");

const createJestConfig = nextJest({
  dir: "./",
});

const customJestConfig = {
  setupFilesAfterEnv: ["<rootDir>/jest.setup.js"],
  moduleNameMapper: {
    "^@/(.*)$": "<rootDir>/$1",
    // lucide-react は ESM-only の main を公開しており、jest がトランスパイルせず
    // "Cannot use import statement outside a module" になるため CJS ビルドへ解決する。
    "^lucide-react$": "<rootDir>/node_modules/lucide-react/dist/cjs/lucide-react.js",
  },
  testEnvironment: "jest-environment-jsdom",
  // scripts/*.test.mjs は node:test で書いたテストで、`node --test` で動かす（package.json の test）。
  // Jest 30 から既定で .mjs もテストとして拾うため、Jest の対象から外す
  testPathIgnorePatterns: ["<rootDir>/scripts/.*\\.test\\.mjs$"],
};

module.exports = createJestConfig(customJestConfig);
