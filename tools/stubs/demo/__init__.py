"""Realistic demo data: a lab with a year of purchases and costs, 90 days of bookings and sessions, and tickets.

``python -m tools.stubs demo seed`` (or ``dev up --demo``) replays the story in ``data/*.json`` through the features'
own commands, with the clock moved to when each thing happened. So approvals, audit trails, status histories and
constraints are the ones the product writes, not rows made up around it.

    timeline       the story's calendar, and the replay in time order
    people         who appears: the personas plus colleagues who never sign in
    inventory      rooms, benches, equipment, licenses, maintenance and loans
    connections    what is connected to what on the benches, and the setup templates to check them against
    bookings       bench bookings, check-ins, session logs and daily figures
    procurement    requisitions from draft to payment, with their documents
    documents      the sample PDFs attached to them
    finance        running costs and their payments
    service_desk   tickets
    live           what is going on in the lab right now
"""
