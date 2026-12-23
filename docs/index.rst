psslift
=======

psslift reads a UVM testbench and writes a PSS model of it: the sequences
become actions, the env becomes the component tree, and the SV glue lets the
lifted PSS drive the bench's own sequencers.

psslift is under construction. ``psslift uvm`` lifts a bench's sequences and
env into a PSS model and runs it on the bench (see the quickstart). Register
models are not lifted yet.

.. toctree::
   :maxdepth: 1
   :caption: Using psslift

   quickstart
   examples
   cli
   rules
   virtual-sequence-benches
   report
   glue

.. toctree::
   :maxdepth: 1
   :caption: Development

   design/psslift-design
   plan/psslift-impl-plan
