module.exports = {
  video: false,
  reporter: "junit",
  reporterOptions: {
    mochaFile: process.env.HELPDESK_CYPRESS_REPORT || "cypress/results/localization-[hash].xml",
  },
  e2e: {
    baseUrl: "http://localhost:8000",
    specPattern: "cypress/*.cy.js",
    supportFile: false,
    defaultCommandTimeout: 25000,
  },
};
