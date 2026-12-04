psslift
=======

psslift reads a UVM testbench and writes a PSS model of it: the sequences
become actions, the env becomes the component tree, and the SV glue lets the
lifted PSS drive the bench's own sequencers.

psslift is under construction. ``psslift uvm`` lifts a bench's sequences
into PSS actions and runs them on the bench (see the quickstart); the env and
component tree come in later steps (see the plan below).

.. toctree::
   :maxdepth: 1
   :caption: Using psslift

   quickstart
   examples
   cli
   rules
   report
   glue

.. toctree::
   :maxdepth: 1
   :caption: Development

   design/psslift-design
   plan/psslift-impl-plan
