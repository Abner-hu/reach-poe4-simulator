.PHONY: test deb docker run clean

test:
	PYTHONPATH=src python3 -m unittest discover -v -s tests -t .

deb:
	packaging/build-deb.sh build

docker:
	docker build -t reach-poe4-simulator .

run:
	PYTHONPATH=src python3 -m poe4sim --pty

clean:
	rm -rf build
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
