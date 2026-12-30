package main

import (
	"embed"
	"io/fs"
)

// the small part of the skill that the graphics card test needs. A project brings its own full copy.
//
//go:embed all:selftest
var self embed.FS

func engineFS() fs.FS { f, _ := fs.Sub(self, "selftest"); return f }
