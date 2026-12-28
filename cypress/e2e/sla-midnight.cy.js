const slaResource = '/api/resource/HD%20Service%20Level%20Agreement';
const policy = Cypress.env('HELPDESK_POLICY') || `SLA midnight test ${Cypress._.random(1000000, 9999999)}`;
let csrfToken;
let created = false;

function editMonday() {
  const workday = ($selects) => [...$selects].find((select) => select.value === 'Monday');
  cy.get('[role="dialog"] select').should(($selects) => {
    expect(workday($selects), 'Monday workday').to.exist;
  }).then(($selects) => {
    cy.wrap(workday($selects)).closest('div.grid').find('button').scrollIntoView().click();
  });
  cy.contains('[role="menuitem"]', /^Edit$/).click();
  return cy.contains('[role="dialog"]', 'Edit workday');
}

function fillTime(label, value) {
  cy.contains('label', label).invoke('attr', 'for').then((id) => {
    cy.get(`[id="${id}"]`).clear().type(value).blur();
  });
}

it('validates a workday, then saves both midnight times and reloads them', () => {
  cy.setCookie('sid', Cypress.env('HELPDESK_SESSION'), { log: false });
  cy.visit('/helpdesk/tickets');
  cy.window().then((win) => {
    csrfToken = win.csrf_token || win.frappe?.csrf_token;
    expect(csrfToken, 'CSRF token').to.be.a('string').and.not.be.empty;
    const params = `fields=${encodeURIComponent(JSON.stringify(['holiday_list']))}&filters=${encodeURIComponent(JSON.stringify({ default_sla: 1 }))}`;
    cy.request(`${slaResource}?${params}`).its('body.data.0.holiday_list').then((holidayList) => {
      cy.request({
        method: 'POST',
        url: slaResource,
        log: false,
        failOnStatusCode: false,
        headers: { 'X-Frappe-CSRF-Token': csrfToken },
        body: {
          service_level: policy,
          holiday_list: holidayList,
          enabled: 0,
          apply_sla_for_resolution: 0,
          priorities: [{ priority: 'Medium', response_time: 3600, resolution_time: 86400, default_priority: 1 }],
          support_and_resolution: [{ workday: 'Monday', start_time: '09:00:00', end_time: '17:00:00' }],
        },
      }).then(({ status, body }) => {
        expect(status, body.exception || 'Create test SLA').to.equal(200);
        created = true;
      });
    });
  });

  cy.location('pathname').should('eq', '/helpdesk/tickets');
  cy.contains('button', 'Helpdesk SLA acceptance').click();
  cy.contains('[role="menuitem"]', /^Settings$/).click();
  cy.contains('[role="dialog"] button', /^SLA Policies$/).click();
  cy.contains('[role="dialog"] .text-base-medium', policy).click();

  editMonday().within(() => {
    fillTime('End time', '08:00');
    cy.contains('button', /^Save$/).click();
    cy.contains('End time must be after start time').should('be.visible');
    fillTime('Start time', '00:00');
    fillTime('End time', '00:00');
    cy.contains('button', /^Save$/).click();
  });
  cy.contains('[role="dialog"]', 'Edit workday').should('not.exist');
  cy.intercept('POST', '**/api/method/frappe.client.set_value').as('savePolicy');
  cy.contains('[role="dialog"] button', /^Save$/).click();
  cy.wait('@savePolicy').its('response.statusCode').should('eq', 200);
  cy.request(`${slaResource}/${encodeURIComponent(policy)}`).its('body.data.support_and_resolution.0').then((day) => {
    expect(day.workday).to.equal('Monday');
    expect(day.start_time).to.match(/^0{1,2}:00:00$/);
    expect(day.end_time).to.match(/^0{1,2}:00:00$/);
  });
  cy.screenshot('sla-workday-midnight', { capture: 'viewport' });
});

afterEach(() => {
  if (created) {
    cy.request({
      method: 'DELETE', url: `${slaResource}/${encodeURIComponent(policy)}`,
      headers: { 'X-Frappe-CSRF-Token': csrfToken }, log: false, failOnStatusCode: false,
    }).its('status').should('eq', 202);
  }
});
