psslift
=======

psslift reads a UVM testbench and writes a PSS model of it: the sequences
become actions, the env becomes the component tree, and the SV glue lets the
lifted PSS drive the bench's own sequencers.

It is for teams that have a UVM bench and want to drive it from PSS without
rewriting its sequences by hand:

.. code-block:: bash

   psslift uvm -f bench.f --uvm packages/uvm/src --env my_env -o lifted

That writes the PSS model, the SV glue, a UVM test and a flow that builds and
runs them, and a report of anything that could not be lifted, each with its
source line. :doc:`quickstart` does this on a small dual-port RAM bench.

.. note::

   psslift is at an early stage and is not on PyPI yet: :doc:`quickstart` has
   the commands that install it from GitHub. ``psslift uvm`` lifts a bench's sequences and env and runs the result on the bench.
   Register models are not lifted yet.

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

Related tools
-------------

* `pssc <https://psstools.github.io/pssc/>`__ compiles the lifted model.
* `pss-uvm-pkg <https://psstools.github.io/pss-uvm-pkg/>`__ is the PSS and
  UVM library the lifted model builds on.
* `All psstools projects <https://psstools.github.io/>`__
